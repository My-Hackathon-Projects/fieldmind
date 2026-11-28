import time

MS_PER_S = 1000.0


def elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * MS_PER_S
