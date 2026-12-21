// Local counterpart of first_five.py. Shares are fractions. Drops are percentage points.
(() => {
  "use strict";
  const demo = Object.freeze([1, .94, .83, .79, .76, .69, .50, .46, .41, .39, .34]);
  const header = ["Breakdown", "Seconds Since Start", "New user first session retention"];
  const sizeLimit = 1024 * 1024;
  const badQuote = "Check the CSV quotes. Close quoted fields and double any quotes inside them.";

  // Read one row at a time. Remember only enough columns to detect extra fields.
  function* rows(text) {
    let i = text.charCodeAt(0) === 0xfeff ? 1 : 0;
    let row = [], nonempty = false;
    while (i <= text.length) {
      let field;
      if (text[i] === '"') {
        const start = ++i;
        for (;;) {
          const end = text.indexOf('"', i);
          if (end < 0) throw Error(badQuote);
          i = end + 1;
          if (text[i] !== '"') break;
          i++;
        }
        field = text.slice(start, i - 1).replace(/""/g, '"');
      } else {
        const start = i;
        while (i < text.length && text[i] !== "," && text[i] !== "\r" && text[i] !== "\n") {
          if (text[i] === '"') throw Error(badQuote);
          i++;
        }
        field = text.slice(start, i);
      }
      // Python's CSV reader limits each decoded field to 131072 code points.
      if (field.length > 131072) {
        let length = 0;
        for (const c of field) {
          if (++length > 131072) throw Error("Choose a CSV with at most 131072 characters per field.");
        }
      }
      field = field.trim();
      if (field) nonempty = true;
      if (row.length < 4) row.push(field);
      const sep = text[i++];
      if (sep === ",") continue;
      if (sep !== undefined && sep !== "\r" && sep !== "\n") throw Error(badQuote);
      if (sep === "\r" && text[i] === "\n") i++;
      if (nonempty) yield row;
      row = [];
      nonempty = false;
    }
  }

  function decimal(field) {
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(field)) {
      throw Error("Use numeric seconds and fractions, such as 30 and 0.94.");
    }
    const value = Number(field);
    if (!Number.isFinite(value)) throw Error("Use finite seconds and fractions.");
    return value;
  }

  function checkShare(value, previous) {
    if (!Number.isFinite(value) || value < 0 || value > 1 || (previous !== undefined && value > previous)) {
      throw Error("Use fractions from 0 to 1 that stay level or decrease.");
    }
    if (previous === undefined && value !== 1) throw Error("Start at 1 at zero seconds.");
  }

  function parse(text) {
    if (typeof text !== "string") throw Error("Choose a UTF-8 CSV file.");
    if (text.length > sizeLimit) throw Error("Choose a CSV no larger than 1 MiB.");
    if (text.includes("\ufeff", 1)) throw Error("Use a single UTF-8 CSV with a BOM only at the start.");
    let bytes = 0;
    for (const c of text) {
      const n = c.codePointAt(0);
      if (!n || (n >= 0xd800 && n <= 0xdfff)) throw Error("Choose a UTF-8 CSV file.");
      bytes += n < 128 ? 1 : n < 2048 ? 2 : n < 65536 ? 3 : 4;
      if (bytes > sizeLimit) throw Error("Choose a CSV no larger than 1 MiB.");
    }

    const points = [];
    let found = false, count = 0, previous;
    for (const row of rows(text)) {
      if (!found) {
        found = row.length === 3 && header.every((s, i) => row[i] === s);
        continue;
      }
      if (row.length !== 3 || row[0] !== "% still playing") {
        throw Error("Choose one total retention curve with no extra breakdowns.");
      }
      if (decimal(row[1]) !== count * 30) {
        throw Error("Use consecutive 30-second readings from zero, without gaps or duplicates.");
      }
      const share = decimal(row[2]);
      checkShare(share, previous);
      if (count < 11) points.push(share);
      previous = share;
      count++;
    }
    if (!found) throw Error("Choose the total New user first session retention CSV.");
    if (count < 11) throw Error("Include every 30-second reading through 300 seconds.");
    return points;
  }

  // toFixed rounds exact midpoints up. Python chooses the even neighbor.
  // Scaling by 2^places is exact, and the remaining factor 5^places is odd.
  function round(value, places) {
    if ((value * 2 ** places) % 1 === .5) {
      const scale = 10 ** places;
      const lower = Math.floor(value * scale);
      return (lower + lower % 2) / scale;
    }
    return Number(value.toFixed(places));
  }

  function analyze(points, seconds) {
    if (!Number.isFinite(seconds) || seconds < 0 || seconds > 300) {
      throw Error("Choose 0 to 300 seconds from player join.");
    }
    if (!Array.isArray(points) || points.length !== 11) {
      throw Error("Use 11 readings from 0 through 300 seconds.");
    }
    for (let i = 0; i < 11; i++) checkShare(points[i], i ? points[i - 1] : undefined);
    const pct = i => round(points[i] * 100, 2);
    const falls = points.slice(1).map((p, i) => round((points[i] - p) * 100, 9));
    const peak = Math.max(...falls);
    const windows = [];
    falls.forEach((drop, i) => {
      if (peak > 0 && drop === peak) {
        windows.push({seconds: [i * 30, (i + 1) * 30], still_playing_pct: [pct(i), pct(i + 1)]});
      }
    });
    const half = points.findIndex(p => p <= .5);
    const lo = Math.floor(seconds / 30), hi = Math.ceil(seconds / 30);
    return {
      largest_drop_pp: round(peak, 2),
      windows,
      first_at_or_below_half_s: half < 0 ? null : half * 30,
      scenario_s_since_join: seconds,
      surrounding_samples: (lo === hi ? [lo] : [lo, hi]).map(i => ({second: i * 30, still_playing_pct: pct(i)}))
    };
  }

  globalThis.FirstFive = Object.freeze({demo, parse, analyze});
})();
