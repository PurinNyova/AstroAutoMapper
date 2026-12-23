"""Audio encoder (Whisper-base pretrained, or from-scratch conformer) + autoregressive token decoder."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import tokens as T

N_PHASE = 5  # beat sin/cos, measure sin/cos, relative-beat ramp


class WhisperEnc(nn.Module):
    def __init__(self, name="openai/whisper-base", weights=None):
        """weights: a Mapper state dict about to be loaded. Its shapes describe the encoder, so nothing is downloaded."""
        super().__init__()
        from transformers import WhisperConfig, WhisperModel
        if weights is None:
            self.w = WhisperModel.from_pretrained(name).encoder
        else:
            ffn, d = weights["enc.w.layers.0.fc1.weight"].shape
            layers = len({k.split(".")[3] for k in weights if k.startswith("enc.w.layers.")})
            # every Whisper size uses 64 dimensions per head; the decoder is thrown away
            self.w = WhisperModel(WhisperConfig(d_model=d, encoder_layers=layers, encoder_attention_heads=d // 64, encoder_ffn_dim=ffn,
                                                decoder_layers=1, decoder_attention_heads=d // 64, decoder_ffn_dim=64)).encoder
        self.d = self.w.config.d_model

    def forward(self, mel, phase_emb):
        w = self.w
        x = F.gelu(w.conv2(F.gelu(w.conv1(mel)))).transpose(1, 2)
        x = x + w.embed_positions.weight[: x.shape[1]] + phase_emb
        for layer in w.layers:
            x = layer(x, attention_mask=None)
        return w.layer_norm(x)


class ConformerEnc(nn.Module):
    def __init__(self, d=384, layers=8, heads=6, kernel=31):
        super().__init__()
        from torchaudio.models import Conformer
        self.inp = nn.Sequential(nn.Conv1d(80, d, 3, padding=1), nn.GELU(), nn.Conv1d(d, d, 3, stride=2, padding=1), nn.GELU())
        self.c = Conformer(d, heads, 4 * d, layers, kernel, dropout=0.1)
        self.d = d

    def forward(self, mel, phase_emb):
        x = self.inp(mel).transpose(1, 2) + phase_emb
        lengths = torch.full((x.shape[0],), x.shape[1], device=x.device)
        return self.c(x, lengths)[0]


class Mapper(nn.Module):
    def __init__(self, encoder="whisper", d=512, layers=6, heads=8, max_len=1024, dropout=0.1,
                 enc_name="openai/whisper-base", weights=None):
        super().__init__()
        self.enc = WhisperEnc(enc_name, weights) if encoder == "whisper" else ConformerEnc()
        self.phase = nn.Linear(N_PHASE, self.enc.d)
        self.bridge = nn.Linear(self.enc.d, d) if self.enc.d != d else nn.Identity()
        self.tok = nn.Embedding(T.V, d)
        self.pos = nn.Embedding(max_len, d)
        for e in (self.tok, self.pos):   # tied output head: N(0,1) init gives logit std ~sqrt(d)
            nn.init.normal_(e.weight, std=0.02)
        layer = nn.TransformerDecoderLayer(d, heads, 4 * d, dropout, batch_first=True, norm_first=True, activation="gelu")
        self.dec = nn.TransformerDecoder(layer, layers)
        self.norm = nn.LayerNorm(d)
        self.max_len = max_len

    def encode(self, mel, phase):
        # phase is per mel frame; encoder runs at half rate
        p = phase[:, ::2][:, : (mel.shape[-1] + 1) // 2]
        return self.bridge(self.enc(mel, self.phase(p)))

    def decode(self, mem, toks):
        L = toks.shape[1]
        x = self.tok(toks) + self.pos.weight[:L]
        causal = torch.triu(torch.full((L, L), float("-inf"), device=toks.device), 1)
        h = self.dec(x, mem, tgt_mask=causal, tgt_key_padding_mask=toks == T.PAD, tgt_is_causal=True)
        return self.norm(h) @ self.tok.weight.T

    def forward(self, mel, phase, toks):
        return self.decode(self.encode(mel, phase), toks)
