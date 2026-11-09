"""Train the mapper. usage: train.py configs/whisper.yaml   (resumes from <out>/last.pt if present)"""
import math, pathlib, random, sys, time
import numpy as np
import torch
import torch.nn.functional as F
import yaml
from torch.utils.tensorboard import SummaryWriter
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
tr, va = Windows(charts, mels, "train", True), Windows(charts, mels, "val", False)
print(f"train windows {len(tr)}  val windows {len(va)}", flush=True)

model = Mapper(cfg["encoder"], **cfg.get("model", {})).to(dev)
enc_p = list(model.enc.parameters())
enc_ids = {id(p) for p in enc_p}
rest = [p for p in model.parameters() if id(p) not in enc_ids]
enc_lr = cfg["lr"] * (cfg.get("enc_lr_mult", 1.0))
opt = torch.optim.AdamW([{"params": enc_p, "lr": enc_lr, "base": enc_lr}, {"params": rest, "lr": cfg["lr"], "base": cfg["lr"]}],
                        weight_decay=0.01, betas=(0.9, 0.98))
print("params %.1fM" % (sum(p.numel() for p in model.parameters()) / 1e6), flush=True)
step = 0
if (out / "last.pt").exists():
    ck = torch.load(out / "last.pt", weights_only=False)
    model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); step = ck["step"]
    random.setstate(ck["py_rng"]); torch.set_rng_state(ck["torch_rng"])
    print("resumed at", step)
if cfg.get("wandb", True):
    import wandb   # mirrors every TensorBoard scalar; same id on resume continues the same run
    wandb.init(project=cfg.get("wandb_project", "astromapper"), name=out.name, id=f"{out.name}-s{cfg['seed']}",
               resume="allow", config=cfg, dir=str(out), sync_tensorboard=True)
tb = SummaryWriter(out / "tb")


def loss_on(batch):
    mel, ph, toks, lm = (x.to(dev, non_blocking=True) for x in batch)
    with torch.autocast("cuda", dtype=torch.bfloat16):
        logits = model(mel.float(), ph, toks[:, :-1])
    ce = F.cross_entropy(logits.float().transpose(1, 2), toks[:, 1:], reduction="none")
    return (ce * lm).sum() / lm.sum()


@torch.no_grad()
def validate(n=40):
    model.eval()
    rng = random.Random(0)
    idx = rng.sample(range(len(va)), min(len(va), n * cfg["batch"]))
    ls = [loss_on(va.batch(idx[i:i + cfg["batch"]])).item() for i in range(0, len(idx), cfg["batch"])]
    model.train()
    return float(np.mean(ls))


model.train()
order, t0 = [], time.time()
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
    for j in range(acc):
        loss = loss_on(tr.batch(idx[j::acc]))
        (loss / acc).backward()
    gn = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    opt.step()
    step += 1
    if step % 50 == 0:
        tb.add_scalar("train/loss", loss.item(), step); tb.add_scalar("train/gnorm", gn.item(), step)
        print(f"{step} loss {loss.item():.4f} {(time.time() - t0) / 50:.2f}s/it", flush=True); t0 = time.time()
    if step % cfg["eval_every"] == 0 or step == cfg["steps"]:
        vl = validate(); tb.add_scalar("val/loss", vl, step); print(f"== {step} val {vl:.4f}", flush=True)
        ck = dict(model=model.state_dict(), opt=opt.state_dict(), step=step, cfg=cfg,
                  py_rng=random.getstate(), torch_rng=torch.get_rng_state(), val=vl)
        torch.save(ck, out / "last.pt.tmp"); pathlib.Path(out / "last.pt.tmp").replace(out / "last.pt")
        best = out / "best.pt"
        if not best.exists() or vl < torch.load(best, weights_only=False, map_location="cpu")["val"]:
            torch.save(dict(model=model.state_dict(), cfg=cfg, step=step, val=vl), best)
