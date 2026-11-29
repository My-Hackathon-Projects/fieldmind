// Travis as a sphere of points: drawn on a canvas, turning slowly about a tilted axis, and moved
// by his state and by the loudness of the microphone or of his answer.

const POINTS = 6000;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
// How far a point may stray along its circle of latitude, in point spacings.
const SCATTER = 1.6;
const SCATTER_SEED = 12.9898;
const SCATTER_SCALE = 43758.5453;
const TILT = 0.38;
const FULL_TURN = Math.PI * 2;
const MS_PER_S = 1000;
// The sphere fills this share of the canvas; the rest leaves room for the points to swell.
const RADIUS_SHARE = 0.38;
const POINT_PX = 1.3;
// Brightness steps: the points are drawn in this many batches, one fill colour each.
const SHADES = 12;
const BACK = [14, 165, 183];
const FRONT = [34, 211, 238];
const BACK_ALPHA = 0.18;
const FRONT_ALPHA = 0.95;
const SHIMMER = 0.18;
const SHIMMER_SPEED = 2.4;
const BREATH_S = 6;
const BREATH = 0.012;
// How quickly the shown loudness follows the measured one, per frame.
const LEVEL_EASE = 0.18;
const SWELL_WAVES = 3;
const RIPPLE_WAVES = 7;
const RIPPLE_SPEED = 6;

// How each view moves the points: spin in turns per second, gather scales the radius, swell
// pushes points out with the microphone, ripple runs waves with the spoken answer.
const IDLE_MOTION = { spin: 1 / 40, gather: 1, swell: 0, ripple: 0 };
const SPEAKING_MOTION = { spin: 1 / 30, gather: 1, swell: 0, ripple: 0.09 };
const MOTION = {
  idle: IDLE_MOTION,
  hello: IDLE_MOTION,
  listening: { spin: 1 / 30, gather: 1, swell: 0.16, ripple: 0 },
  thinking: { spin: 1 / 8, gather: 0.93, swell: 0, ripple: 0 },
  speaking: SPEAKING_MOTION,
  greeting: SPEAKING_MOTION,
  away: { spin: 1 / 120, gather: 1, swell: 0, ripple: 0 },
};

export const motionFor = (view) => MOTION[view] ?? IDLE_MOTION;

// A repeatable number from 0 to 1 for point i.
const scatter = (i) => {
  const x = Math.sin(i * SCATTER_SEED) * SCATTER_SCALE;
  return x - Math.floor(x);
};

// n points spread evenly over the unit sphere, as x, y, z triples. Each point is moved a little
// along its circle of latitude, which keeps the even spread from pole to pole but breaks the
// spiral pattern the plain lattice shows.
export function fibonacciSphere(n) {
  const points = new Float32Array(n * 3);
  const spacing = Math.sqrt((4 * Math.PI) / n);
  for (let i = 0; i < n; i += 1) {
    const y = 1 - ((i + 0.5) * 2) / n;
    const ring = Math.sqrt(1 - y * y);
    const angle = i * GOLDEN_ANGLE
      + ((scatter(i) - 0.5) * spacing * SCATTER) / Math.max(ring, spacing);
    points.set([Math.cos(angle) * ring, y, Math.sin(angle) * ring], i * 3);
  }
  return points;
}

const mix = (a, b, t) => a + (b - a) * t;

function shadeStyles() {
  return [...Array(SHADES).keys()].map((i) => {
    const t = i / (SHADES - 1);
    const [r, g, b] = BACK.map((channel, k) => Math.round(mix(channel, FRONT[k], t)));
    return `rgb(${r} ${g} ${b} / ${mix(BACK_ALPHA, FRONT_ALPHA, t).toFixed(3)})`;
  });
}

export function createSphere(canvas, { reducedMotion = false } = {}) {
  const context = canvas.getContext("2d");
  const points = fibonacciSphere(POINTS);
  const phases = Float32Array.from(Array(POINTS).keys(), (i) => (i * GOLDEN_ANGLE) % FULL_TURN);
  const styles = shadeStyles();
  const batches = Array.from({ length: SHADES }, () => []);
  let view = "idle";
  let target = 0;
  let level = 0;
  let angle = 0;
  let last = 0;
  let frame = 0;
  let scale = 1;

  function resize() {
    scale = window.devicePixelRatio || 1;
    const { width } = canvas.getBoundingClientRect();
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(width * scale);
  }

  function draw(now) {
    const motion = motionFor(view);
    const seconds = now / MS_PER_S;
    const size = canvas.width;
    const centre = size / 2;
    const breath = 1 + BREATH * Math.sin((seconds / BREATH_S) * FULL_TURN);
    const radius = size * RADIUS_SHARE * motion.gather * breath;
    const dot = POINT_PX * scale;
    const cosA = Math.cos(angle);
    const sinA = Math.sin(angle);
    const cosT = Math.cos(TILT);
    const sinT = Math.sin(TILT);
    for (const batch of batches) batch.length = 0;
    for (let i = 0; i < POINTS; i += 1) {
      const px = points[i * 3];
      const py = points[i * 3 + 1];
      const pz = points[i * 3 + 2];
      const swell = motion.swell * level
        * (0.5 + 0.5 * Math.sin(SWELL_WAVES * (px + py) + seconds * 1.3)
          * Math.cos(SWELL_WAVES * pz - seconds));
      const ripple = motion.ripple * level * Math.sin(RIPPLE_WAVES * py - seconds * RIPPLE_SPEED);
      const r = radius * (1 + swell + ripple);
      // Turn about the vertical axis, then tilt towards the viewer.
      const x = px * cosA + pz * sinA;
      const z0 = pz * cosA - px * sinA;
      const y = py * cosT - z0 * sinT;
      const z = py * sinT + z0 * cosT;
      const depth = (z + 1) / 2;
      const shimmer = 1 - SHIMMER * (0.5 + 0.5 * Math.sin(seconds * SHIMMER_SPEED + phases[i]));
      const shade = Math.min(SHADES - 1, Math.floor(depth * shimmer * SHADES));
      batches[shade].push(centre + x * r, centre - y * r);
    }
    context.clearRect(0, 0, size, size);
    batches.forEach((batch, shade) => {
      context.fillStyle = styles[shade];
      context.beginPath();
      for (let k = 0; k < batch.length; k += 2) context.rect(batch[k], batch[k + 1], dot, dot);
      context.fill();
    });
  }

  function tick(now) {
    frame = requestAnimationFrame(tick);
    const dt = last ? (now - last) / MS_PER_S : 0;
    last = now;
    level += (target - level) * LEVEL_EASE;
    angle = (angle + dt * motionFor(view).spin * FULL_TURN) % FULL_TURN;
    // Nothing to draw while the Ask view is not on screen.
    if (canvas.getClientRects().length) draw(now);
  }

  function start() {
    if (reducedMotion || frame) return;
    last = 0;
    frame = requestAnimationFrame(tick);
  }

  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
  }

  // Without motion, a still frame that is drawn again when something changes.
  const still = () => {
    level = target;
    if (reducedMotion && canvas.getClientRects().length) draw(performance.now());
  };

  new ResizeObserver(() => {
    resize();
    still();
  }).observe(canvas);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else start();
  });
  resize();
  start();

  return {
    setView(next) {
      view = next;
      still();
    },
    setLevel(value) {
      target = value;
      if (reducedMotion) still();
    },
  };
}
