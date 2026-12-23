"""Train the mapper. usage: train.py configs/whisper.yaml   (resumes from <out>/last.pt if present)
Fine-tuning keys: init (weights-only start), freeze_audio, rank_weight (tap-order contrast loss), keep_all."""
import math, pathlib, random, sys, time
import numpy as np
import torch
import torch.nn.functional as F
import yaml
from torch.utils.tensorboard import SummaryWriter
from astromapper import tokens as T
from astromapper.contrast import disrupt
from astromapper.data import Windows
from astromapper.model import Mapper

cfg = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
out = pathlib.Path(cfg["out"]); out.mkdir(parents=True, exist_ok=True)
random.seed(cfg["seed"]); np.random.seed(cfg["seed"]); torch.manual_seed(cfg["seed"])
dev = "cuda"
torch.backends.cuda.matmul.allow_tf32 = True

charts = torch.load("cache/charts.pt", weights_only=False)
sids = {c["sid"] for c in charts}
mels = {s: torch.load(f"cache/mel/{s}.pt") for s in sids if pathlib.Path(f"cache/mel/{s}.pt").exists()}
dataset = Windows
if cfg.get('inpaint'):
    from astromapper.inpaint import GapWindows
    dataset = GapWindows
tr, va = dataset(charts, mels, "train", True), dataset(charts, mels, "val", False)
print(f"train windows {len(tr)}  val windows {len(va)}", flush=True)

model = Mapper(cfg["encoder"], **cfg.get("model", {})).to(dev)
finetune, frozen = "init" in cfg, [model.enc, model.phase] if cfg.get("freeze_audio") else []
if finetune:
    model.load_state_dict(torch.load(cfg["init"], map_location="cpu", weights_only=False)["model"], strict=True)
    print("initialized from", cfg["init"], flush=True)
for m in frozen:
    m.requires_grad_(False)
enc_p = list(model.enc.parameters())
enc_ids = {id(p) for p in enc_p}
rest = [p for p in model.parameters() if id(p) not in enc_ids]
enc_lr = cfg["lr"] * (cfg.get("enc_lr_mult", 1.0))
opt = torch.optim.AdamW([{"params": enc_p, "lr": enc_lr, "base": enc_lr}, {"params": rest, "lr": cfg["lr"], "base": cfg["lr"]}],
                        weight_decay=0.01, betas=(0.9, 0.98))
print("params %.1fM" % (sum(p.numel() for p in model.parameters()) / 1e6), flush=True)
step, order = 0, []
if (out / "last.pt").exists():
    ck = torch.load(out / "last.pt", weights_only=False)
    model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); step = ck["step"]; order = ck.get("order", [])
    random.setstate(ck["py_rng"]); torch.set_rng_state(ck["torch_rng"])
    print("resumed at", step)
if cfg.get("wandb", True):
    import wandb   # mirrors every TensorBoard scalar; same id on resume continues the same run
    wandb.init(project=cfg.get("wandb_project", "astromapper"), name=out.name, id=f"{out.name}-s{cfg['seed']}",
               resume="allow", config=cfg, dir=str(out), sync_tensorboard=True)
tb = SummaryWriter(out / "tb")


def train_mode():
    model.train()
    for m in frozen:
        m.eval()


def loss_on(batch, edit_rng=None, rank_weight=0.0):
    """Masked cross-entropy, plus the ranking loss when rank_weight > 0. edit_rng enables ranking statistics."""
    pairs = [] if edit_rng is None else [
        (j, *e) for j, row in enumerate(batch[2].tolist())
        if (e := disrupt([t for t in row if t != T.PAD], edit_rng))]
    mel, ph, toks, lm = (x.to(dev, non_blocking=True) for x in batch)
    with torch.autocast("cuda", dtype=torch.bfloat16):
        with torch.set_grad_enabled(torch.is_grad_enabled() and not frozen):
            mem = model.encode(mel.float(), ph)
        logits = model.decode(mem, toks[:, :-1])
    ce = F.cross_entropy(logits.float().transpose(1, 2), toks[:, 1:], reduction="none")
    loss = (ce * lm).sum() / lm.sum()
    tgt = toks[:, 1:]
    part = lambda lo, n: (ce.detach() * (m := lm & (tgt >= lo) & (tgt < lo + n))).sum() / m.sum().clamp_min(1)
    st = dict(ce=loss.detach(), ce_time=part(T.T0, T.W), ce_pos=part(T.P0, len(T.POSITIONS)))
    if pairs:
        js = torch.tensor([j for j, _, _ in pairs], device=dev)
        ed, w = toks[js], torch.zeros(len(pairs), toks.shape[1] - 1, device=dev)
        for k, (_, seq, idx) in enumerate(pairs):
            ed[k, :len(seq)] = torch.tensor(seq, device=dev)
            w[k, torch.tensor(idx, device=dev) - 1] = 1 / len(idx)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            le = model.decode(mem[js], ed[:, :-1])
        ce_ed = F.cross_entropy(le.float().transpose(1, 2), ed[:, 1:], reduction="none")
        margin = ((ce_ed - ce[js]) * w).sum(1)      # human score - edited score
        rank = F.softplus(-margin).mean()
        loss = loss + rank_weight * rank
        st.update(rank=rank.detach(), rank_acc=(margin > 0).float().mean(), margin=margin.detach().mean())
    if edit_rng is not None:
        st["coverage"] = torch.tensor(len(pairs) / len(toks))
    return loss, st


def means(stats):
    return {k: float(np.mean([s[k].item() for s in stats if k in s])) for k in dict.fromkeys(k for s in stats for k in s)}


@torch.no_grad()
def validate(n=40):
    model.eval()
    rng, edit_rng = random.Random(0), random.Random(0) if finetune and not cfg.get('inpaint') else None
    idx = rng.sample(range(len(va)), min(len(va), n * cfg["batch"]))
    m = means([loss_on(va.batch(idx[i:i + cfg["batch"]]), edit_rng)[1] for i in range(0, len(idx), cfg["batch"])])
    train_mode()
    for k, v in m.items():
        tb.add_scalar("val/loss" if k == "ce" else f"val/{k}", v, step)
    print(f"== {step} val {m['ce']:.4f}", {k: round(v, 4) for k, v in m.items()} if finetune else "", flush=True)
    return m["ce"]


train_mode()
if finetune and step == 0:
    validate()
stats, rank_weight, t0 = [], cfg.get("rank_weight", 0.0), time.time()
freeze = cfg.get("freeze_enc_steps", 0)
while step < cfg["steps"]:
    if not order:
        order = list(range(len(tr))); random.shuffle(order)
    idx = [order.pop() for _ in range(min(cfg["batch"], len(order)))]
    lr_f = min(1, (step + 1) / cfg["warmup"]) * 0.5 * (1 + math.cos(math.pi * min(1, step / cfg["steps"])))
    for g in opt.param_groups:
        g["lr"] = g["base"] * lr_f
    opt.param_groups[0]["lr"] *= step >= freeze
    opt.zero_grad(set_to_none=True)
    acc = cfg.get("accum", 1)   # split the batch into `acc` micro-batches to save memory; same effective batch
    if finetune:     # dropout depends on the step only, so runs with extra forward passes stay matched
        torch.manual_seed(cfg["seed"] * 1_000_003 + step)
    for j in range(acc):
        edit_rng = random.Random(cfg["seed"] * 1_000_003 + step * acc + j) if rank_weight else None
        loss, st = loss_on(tr.batch(idx[j::acc]), edit_rng, rank_weight)
        stats.append(st)
        (loss / acc).backward()
    gn = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    opt.step()
    step += 1
    if step % 50 == 0:
        m, stats = means(stats), []
        for k, v in m.items():
            tb.add_scalar(f"train/avg_{k}", v, step)
        tb.add_scalar("train/loss", loss.item(), step); tb.add_scalar("train/gnorm", gn.item(), step)
        print(f"{step} loss {loss.item():.4f} {(time.time() - t0) / 50:.2f}s/it",
              {k: round(v, 4) for k, v in m.items()} if finetune else "", flush=True); t0 = time.time()
    if step % cfg["eval_every"] == 0 or step == cfg["steps"]:
        vl = validate()
        ck = dict(model=model.state_dict(), opt=opt.state_dict(), step=step, cfg=cfg, order=order,
                  py_rng=random.getstate(), torch_rng=torch.get_rng_state(), val=vl)
        torch.save(ck, out / "last.pt.tmp"); pathlib.Path(out / "last.pt.tmp").replace(out / "last.pt")
        best = out / "best.pt"
        if not best.exists() or vl < torch.load(best, weights_only=False, map_location="cpu")["val"]:
            torch.save(dict(model=model.state_dict(), cfg=cfg, step=step, val=vl), best)
        if cfg.get("keep_all"):
            torch.save(dict(model=model.state_dict(), cfg=cfg, step=step, val=vl), out / f"step_{step}.pt")
