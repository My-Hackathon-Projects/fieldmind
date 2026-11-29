import json
import shutil
import subprocess
from typing import Any

import pytest

from server.settings import settings

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
MODULE = (settings.web_dir / "js" / "sphere.js").as_uri()
POINTS = 6000
TOLERANCE = 1e-5
# Each tenth of the height of a sphere holds a tenth of its surface (Archimedes), so an even
# spread puts a tenth of the points in each band.
BANDS = 10


def _sphere(expression: str, inputs: Any = None) -> Any:
    assert NODE is not None
    script = (f"const m = await import({json.dumps(MODULE)});"
              f"const inputs = {json.dumps(inputs)};"
              f"process.stdout.write(JSON.stringify({expression}));")
    result = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                            text=True, check=True, timeout=NODE_TIMEOUT_S)
    return json.loads(result.stdout)


@needs_node
def test_the_points_lie_on_the_unit_sphere_spread_evenly_from_pole_to_pole() -> None:
    shown = _sphere("""(() => {
  const p = m.fibonacciSphere(inputs);
  const radii = [];
  const bands = new Array(10).fill(0);
  for (let i = 0; i < p.length; i += 3) {
    radii.push(Math.hypot(p[i], p[i + 1], p[i + 2]));
    bands[Math.min(9, Math.floor((p[i + 1] + 1) * 5))] += 1;
  }
  return { count: p.length / 3, low: Math.min(...radii), high: Math.max(...radii), bands };
})()""", POINTS)

    assert shown["count"] == POINTS
    assert 1 - TOLERANCE < shown["low"] <= shown["high"] < 1 + TOLERANCE
    assert all(abs(band - POINTS / BANDS) <= 1 for band in shown["bands"])


@needs_node
def test_each_state_moves_the_points_its_own_way() -> None:
    motion = _sphere("Object.fromEntries(inputs.map((v) => [v, m.motionFor(v)]))",
                     ["idle", "hello", "greeting", "listening", "thinking", "speaking", "away"])

    assert motion["thinking"]["spin"] > motion["idle"]["spin"]
    assert motion["thinking"]["gather"] < 1
    assert motion["listening"]["swell"] > 0
    assert motion["speaking"]["ripple"] > 0
    assert motion["away"]["spin"] < motion["idle"]["spin"]
    assert motion["hello"] == motion["idle"]
    assert motion["greeting"] == motion["speaking"]
