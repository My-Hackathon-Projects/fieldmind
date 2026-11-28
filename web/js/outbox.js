// Entries logged on the phone, kept on the phone until the laptop has stored them. They are sent
// one at a time, oldest first; the laptop records each id once, so a resend is harmless.
const OUTBOX_KEY = "fieldmind.outbox";
const ID_BYTES = 16;
const HEX = 16;
const TWO_DIGITS = 2;
const MS_PER_MINUTE = 60000;
const MINUTES_PER_HOUR = 60;
const ISO_SECONDS = 19;
export const RETRY_FIRST_MS = 2000;
export const RETRY_MAX_MS = 60000;
// The laptop will never take these as they are; anything else (laptop away, a model server
// starting, too many requests, pairing renewed) can succeed later.
const REFUSED = new Set([413, 422]);

export function newEntryId(random = globalThis.crypto) {
  return [...random.getRandomValues(new Uint8Array(ID_BYTES))]
    .map((byte) => byte.toString(HEX).padStart(TWO_DIGITS, "0")).join("");
}

function pad(number) {
  return String(number).padStart(TWO_DIGITS, "0");
}

// The time with the phone's own UTC offset, so the laptop stores the phone's calendar day.
export function localTimestamp(date) {
  const offset = -date.getTimezoneOffset();
  const local = new Date(date.getTime() + offset * MS_PER_MINUTE).toISOString();
  const sign = offset < 0 ? "-" : "+";
  const minutes = Math.abs(offset);
  return `${local.slice(0, ISO_SECONDS)}${sign}${pad(Math.floor(minutes / MINUTES_PER_HOUR))}:`
    + `${pad(minutes % MINUTES_PER_HOUR)}`;
}

export function request({ id, wellbore, text, earlier, logged_at: loggedAt }) {
  return { id, wellbore, text, earlier, logged_at: loggedAt };
}

function summary(items) {
  return {
    waiting: items.filter((item) => !item.refused).length,
    refused: items.filter((item) => item.refused),
  };
}

// storage: localStorage or a stand-in; send(item) resolves with the laptop's answer or throws
// an error with the HTTP status (0 when the laptop is unreachable).
export function createOutbox({ storage, send, schedule = setTimeout, cancel = clearTimeout,
  onChange = () => {}, onSent = () => {} }) {
  let running = null;
  let again = false;
  let delay = RETRY_FIRST_MS;
  let timer = null;

  const read = () => JSON.parse(storage.getItem(OUTBOX_KEY) ?? "[]");
  function write(items) {
    storage.setItem(OUTBOX_KEY, JSON.stringify(items));
    onChange(summary(items));
  }

  function retryLater(err) {
    console.warn(`Entries stay on this phone; next try in ${delay} ms`, err);
    timer = schedule(flush, delay);
    delay = Math.min(delay * 2, RETRY_MAX_MS);
  }

  async function sendAll() {
    for (let item = read().find((it) => !it.refused); item;
      item = read().find((it) => !it.refused)) {
      const { id } = item;
      try {
        const answer = await send(request(item));
        write(read().filter((it) => it.id !== id));
        delay = RETRY_FIRST_MS;
        onSent(item, answer);
      } catch (err) {
        if (!REFUSED.has(err.status)) {
          retryLater(err);
          return;
        }
        write(read().map((it) => (it.id === id ? { ...it, refused: err.message } : it)));
      }
    }
  }

  function flush() {
    cancel(timer);
    timer = null;
    if (running) {
      again = true;
      return running;
    }
    running = (async () => {
      do {
        again = false;
        await sendAll();
      } while (again && timer === null);
    })().finally(() => {
      running = null;
    });
    return running;
  }

  return {
    add(item) {
      write([...read(), item]);
      return flush();
    },
    flush,
    summary: () => summary(read()),
  };
}
