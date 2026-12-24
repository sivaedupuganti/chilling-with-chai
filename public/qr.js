// Minimal self-contained QR Code SVG renderer (Version 2-4, Byte mode, ECC L)
// Zero external dependencies — works offline on local Wi-Fi TVs!
(function () {
  const GF_EXP = new Uint8Array(512);
  const GF_LOG = new Uint8Array(256);
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) GF_EXP[i] = GF_EXP[i - 255];

  function gfMul(a, b) {
    if (a === 0 || b === 0) return 0;
    return GF_EXP[GF_LOG[a] + GF_LOG[b]];
  }

  function polyMul(p, q) {
    const out = new Uint8Array(p.length + q.length - 1);
    for (let i = 0; i < p.length; i++) {
      for (let j = 0; j < q.length; j++) {
        out[i + j] ^= gfMul(p[i], q[j]);
      }
    }
    return out;
  }

  function rsGenerator(degree) {
    let g = new Uint8Array([1]);
    for (let i = 0; i < degree; i++) {
      g = polyMul(g, new Uint8Array([1, GF_EXP[i]]));
    }
    return g;
  }

  function rsRemainder(data, ecCount) {
    const gen = rsGenerator(ecCount);
    const buf = new Uint8Array(data.length + ecCount);
    buf.set(data);
    for (let i = 0; i < data.length; i++) {
      const coef = buf[i];
      if (coef !== 0) {
        for (let j = 0; j < gen.length; j++) {
          buf[i + j] ^= gfMul(gen[j], coef);
        }
      }
    }
    return buf.slice(data.length);
  }

  // Version table for ECC Level L (single block)
  const VERSIONS = [
    null,
    { size: 21, dataBytes: 19, ecBytes: 7, align: [] },
    { size: 25, dataBytes: 34, ecBytes: 10, align: [6, 18] },
    { size: 29, dataBytes: 55, ecBytes: 15, align: [6, 22] },
    { size: 33, dataBytes: 80, ecBytes: 20, align: [6, 26] },
    { size: 37, dataBytes: 108, ecBytes: 26, align: [6, 30] },
  ];

  function encodeBits(text, dataBytes) {
    const bytes = new TextEncoder().encode(text);
    const bits = [];
    const push = (val, len) => {
      for (let i = len - 1; i >= 0; i--) bits.push((val >> i) & 1);
    };
    push(0b0100, 4); // byte mode
    push(bytes.length, 8);
    for (const b of bytes) push(b, 8);
    const totalBits = dataBytes * 8;
    const term = Math.min(4, totalBits - bits.length);
    push(0, term);
    while (bits.length % 8 !== 0) bits.push(0);

    const out = new Uint8Array(dataBytes);
    for (let i = 0; i < bits.length / 8; i++) {
      let val = 0;
      for (let b = 0; b < 8; b++) val = (val << 1) | bits[i * 8 + b];
      out[i] = val;
    }
    let idx = bits.length / 8;
    let pad = 0xec;
    while (idx < dataBytes) {
      out[idx++] = pad;
      pad = pad === 0xec ? 0x11 : 0xec;
    }
    return out;
  }

  function makeQRMatrix(text) {
    const byteLen = new TextEncoder().encode(text).length;
    let ver = 1;
    while (ver < VERSIONS.length && VERSIONS[ver].dataBytes - 2 < byteLen) ver++;
    if (ver >= VERSIONS.length) return null;

    const spec = VERSIONS[ver];
    const size = spec.size;
    const data = encodeBits(text, spec.dataBytes);
    const ec = rsRemainder(data, spec.ecBytes);
    const codewords = new Uint8Array(data.length + ec.length);
    codewords.set(data);
    codewords.set(ec, data.length);

    const modules = Array.from({ length: size }, () => new Int8Array(size).fill(-1));

    const placeFinder = (r0, c0) => {
      for (let r = -1; r <= 7; r++) {
        for (let c = -1; c <= 7; c++) {
          const rr = r0 + r;
          const cc = c0 + c;
          if (rr < 0 || rr >= size || cc < 0 || cc >= size) continue;
          const inOuter = r >= 0 && r <= 6 && c >= 0 && c <= 6;
          const isDark =
            inOuter &&
            (r === 0 || r === 6 || c === 0 || c === 6 || (r >= 2 && r <= 4 && c >= 2 && c <= 4));
          modules[rr][cc] = isDark ? 1 : 0;
        }
      }
    };

    placeFinder(0, 0);
    placeFinder(0, size - 7);
    placeFinder(size - 7, 0);

    // Alignment patterns
    const pos = spec.align;
    for (let i = 0; i < pos.length; i++) {
      for (let j = 0; j < pos.length; j++) {
        const ar = pos[i];
        const ac = pos[j];
        if (modules[ar][ac] !== -1) continue;
        for (let r = -2; r <= 2; r++) {
          for (let c = -2; c <= 2; c++) {
            const dist = Math.max(Math.abs(r), Math.abs(c));
            modules[ar + r][ac + c] = dist === 2 || dist === 0 ? 1 : 0;
          }
        }
      }
    }

    // Timing patterns
    for (let i = 8; i < size - 8; i++) {
      modules[6][i] = i % 2 === 0 ? 1 : 0;
      modules[i][6] = i % 2 === 0 ? 1 : 0;
    }

    // Reserve format info + dark module
    modules[size - 8][8] = 1;
    const isReserved = (r, c) =>
      (r < 9 && c < 9) ||
      (r < 9 && c >= size - 8) ||
      (r >= size - 8 && c < 9) ||
      modules[r][c] !== -1;

    // Place data bits (mask 0 will be applied next)
    const reserved = Array.from({ length: size }, (_, r) =>
      Array.from({ length: size }, (_, c) => isReserved(r, c))
    );

    let bitIdx = 0;
    const totalBits = codewords.length * 8;
    let upward = true;
    for (let col = size - 1; col > 0; col -= 2) {
      if (col === 6) col--;
      for (let rowStep = 0; rowStep < size; rowStep++) {
        const row = upward ? size - 1 - rowStep : rowStep;
        for (let dx = 0; dx < 2; dx++) {
          const c = col - dx;
          if (reserved[row][c]) continue;
          let bit = 0;
          if (bitIdx < totalBits) {
            bit = (codewords[bitIdx >> 3] >> (7 - (bitIdx & 7))) & 1;
            bitIdx++;
          }
          // Mask pattern 0: (row + c) % 2 === 0
          if ((row + c) % 2 === 0) bit ^= 1;
          modules[row][c] = bit;
        }
      }
      upward = !upward;
    }

    // Format info for ECC L (01) + Mask 0 (000) => 0x77C4 (15 bits MSB first)
    const fmt = 0x77c4;
    const fmtBit = (i) => (fmt >> i) & 1;
    for (let i = 0; i <= 5; i++) modules[8][i] = fmtBit(14 - i);
    modules[8][7] = fmtBit(8);
    modules[8][8] = fmtBit(7);
    modules[7][8] = fmtBit(6);
    for (let i = 0; i <= 5; i++) modules[5 - i][8] = fmtBit(5 - i);

    for (let i = 0; i <= 7; i++) modules[size - 1 - i][8] = fmtBit(14 - i);
    for (let i = 0; i <= 7; i++) modules[8][size - 8 + i] = fmtBit(7 - i);

    return modules;
  }

  window.renderQRSvg = function (text, pixelSize = 220) {
    const matrix = makeQRMatrix(text);
    if (!matrix) return "";
    const n = matrix.length;
    const margin = 2;
    const total = n + margin * 2;
    let paths = "";
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (matrix[r][c] === 1) {
          paths += `M${c + margin},${r + margin}h1v1h-1z`;
        }
      }
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${total} ${total}" width="${pixelSize}" height="${pixelSize}" shape-rendering="crispEdges" role="img" aria-label="QR code to join room"><rect width="${total}" height="${total}" fill="#ffffff" rx="0.8"/><path d="${paths}" fill="#18181b"/></svg>`;
  };
})();
