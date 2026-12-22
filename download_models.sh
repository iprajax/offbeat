#!/bin/zsh
# Download model files into models/ (needs the `hf` CLI: brew install huggingface-cli).
#   ./download_models.sh          YuE2-3B Q8_0 + VAE F16 + sidecars (~4.6 GB) — required
#   ./download_models.sh cover    + SheetSage2, Qwen3-ASR 1.7B, Mel-Band RoFormer (~5.5 GB) — Cover tab + take checks
#   ./download_models.sh studio   + HTDemucs 6-stem, Qwen3 forced aligner, CED tagger, Dettato MIDI, Silero VAD (~1.3 GB)
#   ./download_models.sh flash    + ACE Music v1 Flash Q8_0 (6.8 GB) — newest engine, songs up to 10 minutes
#   ./download_models.sh ace      + ACE-Step 1.5 Turbo BF16 (10.1 GB) — second engine (MIT)
#   ./download_models.sh extra    + YuE2 Q4_0 (2.7 GB), BF16 (7.3 GB) and VAE F32 (0.5 GB), Flash Q4_0 (4.9 GB) — model choices
#   ./download_models.sh lab      + Lab tools (~27 GB): drum/FX sounds, sung-note reader, voice conversion, air restore,
#                                 described-sound separation, listening model (non-commercial), second cover engine (non-commercial)
#   ./download_models.sh all      everything
set -e
cd "$(dirname "$0")/models"
Y=audio-cpp/Yue2-3B-GGUF
G=audio-cpp/audio.cpp-gguf
SIDE=(sidecars/yue2-generation-config.json sidecars/yue2-model-config.json sidecars/yue2-qwen.tiktoken sidecars/yue2-vae-config.json)
hf download $Y yue2-3b-q8_0.gguf yue2-vae-f16.gguf README.md $SIDE --local-dir Yue2-3B-GGUF
want() { [[ "${1:-}" == "$2" || "${1:-}" == all ]]; }
if want "${1:-}" cover || want "${1:-}" studio; then
  hf download audio-cpp/SheetSage2-GGUF sheetsage2-orig.gguf README.md --local-dir SheetSage2-GGUF
  hf download $G Qwen3-ASR-1.7B-GGUF/qwen3-asr-1.7b-q8_0.gguf --local-dir .
  hf download $G Mel-Band-RoFormer-GGUF/mel-band-roformer-q8_0.gguf --local-dir .
fi
if want "${1:-}" studio; then
  hf download $G HTDemucs-6stems-GGUF/htdemucs-6stems-q8_0.gguf HTDemucs-GGUF/htdemucs-q8_0.gguf \
    CED-GGUF/ced-tiny-f32.gguf CED-GGUF/LICENSE Dettato-GGUF/dettato-f16.gguf \
    Qwen3-ForcedAligner-0.6B-GGUF/qwen3-forced-aligner-0.6b-q8_0.gguf --local-dir .
  mkdir -p silero_vad
  [[ -f silero_vad/silero_vad_16k.safetensors ]] || curl -fL -o silero_vad/silero_vad_16k.safetensors \
    https://raw.githubusercontent.com/0xShug0/audio.cpp/main/assets/framework/models/silero_vad/silero_vad_16k.safetensors
fi
if want "${1:-}" flash; then
  hf download audio-cpp/ACE-Music-V1-Flash-GGUF ace-music-v1-flash-q8_0.gguf LICENSE NOTICE --local-dir ACE-Music-V1-Flash-GGUF
fi
if want "${1:-}" ace; then
  hf download $G ACE-Step1.5-GGUF/turbo/ace-step-1.5-turbo-bf16.gguf --local-dir .
fi
if want "${1:-}" extra; then
  hf download $Y yue2-3b-q4_0.gguf yue2-3b-bf16.gguf yue2-vae-f32.gguf --local-dir Yue2-3B-GGUF
  hf download audio-cpp/ACE-Music-V1-Flash-GGUF ace-music-v1-flash-q4_0.gguf --local-dir ACE-Music-V1-Flash-GGUF
fi
if want "${1:-}" lab; then
  # hf download verifies hashes; the engine's own `audiocpp_model_manager install` works too but verifies big files slowly
  hf download $G Stable-Audio-3-Small-SFX-GGUF/stable-audio-3-small-sfx-q8_0.gguf \
    Stable-Audio-3-Small-Music-GGUF/stable-audio-3-small-music-q8_0.gguf \
    MuLaCover-GGUF/mulacover-q8_0.gguf MuLaCover-GGUF/MODEL_LICENSE --local-dir .
  hf download audio-cpp/SoulX-Singer-GGUF ROSVOT-GGUF/rosvot-f32.gguf SoulX-Singer-SVC-GGUF/soulx-singer-svc-q8_0.gguf --local-dir .
  hf download audio-cpp/UniverSR-GGUF universr-audio-orig.gguf --local-dir UniverSR-GGUF || audiocpp_model_manager install universr_audio_orig
  hf download audio-cpp/SAM-Audio-GGUF sam-audio-base-q8_0.gguf --local-dir SAM-Audio-GGUF
  hf download audio-cpp/Magenta-RealTime-2-GGUF magenta-rt2-small-q8_0.gguf --local-dir Magenta-RealTime-2-GGUF
  hf download audio-cpp/Audio-Flamingo-GGUF music-flamingo-2601-q8_0.gguf --local-dir Audio-Flamingo-GGUF
fi
command -v abc2midi >/dev/null || echo "Tip: brew install abcmidi  (score → MIDI export)"
echo "Models ready."
