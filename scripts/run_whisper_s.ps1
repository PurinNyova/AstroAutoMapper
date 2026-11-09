Set-Location E:\Code\AstroAutoMapper
$env:PYTORCH_CUDA_ALLOC_CONF = "expandable_segments:True"
uv run python scripts/train.py configs/whisper_s.yaml *> runs_whisper_s_log.txt
