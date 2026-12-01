"""Mesure la vitesse du Whisper CPU de secours (lot G2), sans réseau.

En ligne, le 01/12, une transcription de 11,2 s d'audio a affiché 41,9 s. Ce
chiffre comprend l'attente du GPU refusé (la durée part d'avant l'appel
ZeroGPU) : ce script mesure le Whisper seul, avec plusieurs réglages, pour
savoir lequel accélérer sans changer le texte.

Réglages comparés : nombre de threads torch (1, 2, 4) et max_new_tokens (48,
le réglage actuel, et 32). Chaque réglage transcrit le même audio 2 fois ; on
garde le meilleur temps et on compare le texte à celui du réglage actuel.

Ne télécharge rien (HF_HUB_OFFLINE=1) : le modèle doit être déjà en cache.
N'écrit rien : lit seulement l'audio passé en argument.

Usage (PowerShell) :
    $env:PYTHONIOENCODING='utf-8'; $env:HF_HUB_OFFLINE='1'
    .\\.venv\\Scripts\\python.exe scripts\\mesurer_whisper_cpu.py "data\\demo_audio\\trajet ouakam_palais.wav"
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asr import transcribe  # noqa: E402

REGLAGES = [(4, 48), (2, 48), (1, 48), (4, 32)]
REPETITIONS = 2


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    import torch

    audio = transcribe.load_audio(Path(sys.argv[1]).read_bytes())
    print(f"Audio : {len(audio) / transcribe.SAMPLE_RATE:.1f} s ; CPU vus par Python : {os.cpu_count()}")
    debut = time.perf_counter()
    modele = transcribe.load_model()
    print(f"Chargement : {time.perf_counter() - debut:.1f} s ({transcribe.MODELE_CHARGE})\n")

    reference = None
    for threads, jetons in REGLAGES:
        torch.set_num_threads(threads)
        transcribe.MAX_NEW_TOKENS = jetons
        temps, texte = [], ""
        for _ in range(REPETITIONS):
            depart = time.perf_counter()
            texte = transcribe.transcrire(modele, audio)
            temps.append(time.perf_counter() - depart)
        if reference is None:
            reference = texte
        identique = "identique" if texte == reference else "DIFFÉRENT"
        print(f"threads={threads} max_new_tokens={jetons} : {min(temps):.1f} s ({identique}) {texte!r}")


if __name__ == "__main__":
    main()
