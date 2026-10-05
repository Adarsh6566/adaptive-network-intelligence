"""Deterministic sub-seed derivation from one master seed.

The repository had no seed derivation convention before this: `run.seed` was a single
integer handed to every UDP sender, and it was used only to generate payload bytes.
That is adequate for a CBR calibration run where nothing else is random, and wholly
inadequate for a layered stochastic workload -- a single shared RNG would make every
layer's draws depend on every other layer's call order, so changing one layer's flow
count would silently change the burst pattern of an unrelated layer.

Derivation is by name, not by position:

    sub_seed(master, "burst") -> stable 63-bit integer

so adding, removing or reordering layers cannot disturb the others. The name is
hashed with BLAKE2b rather than Python's hash(), because hash() is randomised per
process for str inputs and would destroy reproducibility across runs.

WHAT IS AND IS NOT REPRODUCIBLE. The same config and master seed reproduce the same
GENERATING PROCESS: identical schedules, identical transfer sizes, identical start
offsets, identical payloads. They do NOT reproduce packet-for-packet identical
captures. The emulator does not offer that -- kernel scheduling, TCP's own timing and
veth queueing all vary between runs. Claiming packet-level determinism would be
false, so the schedule itself is written to the artifact as the authoritative record
of intended demand.
"""

import hashlib
import random

MASK63 = (1 << 63) - 1

# Fixed layer names. Declared here so a config typo fails loudly at resolution time
# rather than silently producing an unrelated-but-valid seed.
LAYERS = (
    "background",      # layer A
    "diurnal",         # layer B
    "burst",           # layer C
    "short_tcp",       # layer D
    "long_tcp",        # layer E
    "udp",             # layer F
    "probe",           # layer G
    "event",           # workload-level regime change
    "payload",         # packet contents
)


def sub_seed(master_seed: int, name: str) -> int:
    """Stable sub-seed for a named layer.

    BLAKE2b over "<master>:<name>" and not hash(): PYTHONHASHSEED randomisation
    makes str hashing differ between processes, and the senders run as separate
    processes. A seed that changes between the parent and the child it configures
    would be the worst kind of irreproducibility -- invisible and intermittent.
    """
    if name not in LAYERS:
        raise ValueError(f"unknown layer {name!r}; known: {sorted(LAYERS)}")
    digest = hashlib.blake2b(f"{int(master_seed)}:{name}".encode("utf-8"),
                             digest_size=8).digest()
    return int.from_bytes(digest, "big") & MASK63


def rng_for(master_seed: int, name: str) -> random.Random:
    return random.Random(sub_seed(master_seed, name))


def all_sub_seeds(master_seed: int) -> dict:
    """Every layer's sub-seed, for recording in the manifest.

    Written to the artifact so a run can be reproduced from the manifest alone,
    without re-deriving and hoping the derivation function has not changed.
    """
    return {name: sub_seed(master_seed, name) for name in LAYERS}


def stream_seed(master_seed: int, name: str, index: int) -> int:
    """Per-stream seed inside a layer, e.g. the 37th short TCP transfer.

    Derived from the layer sub-seed and the index so that each generator process can
    be given its own seed and reproduce its own draws independently. Without this,
    reproducing stream 37 would require replaying streams 0-36 in order.
    """
    base = sub_seed(master_seed, name)
    digest = hashlib.blake2b(f"{base}:{int(index)}".encode("utf-8"),
                             digest_size=8).digest()
    return int.from_bytes(digest, "big") & MASK63
