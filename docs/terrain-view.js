/* Offline renderer. Grid-space x points east, y south; horizontal distances are metres. */
(() => {
  "use strict";
  const byId = (id) => document.getElementById(id);
  const data = window.TRACE_TERRAIN;
  const canvas = byId("terrain");
  const ctx = canvas.getContext("2d");
  if (!data || !ctx) return;
  const { nx, ny, heights, step_m: step } = data;
  if (
    nx < 2 ||
    ny < 2 ||
    !Number.isFinite(step) ||
    step <= 0 ||
    heights.length !== nx * ny ||
    !heights.every(Number.isFinite)
  )
    return;
  const lo = Math.min(...heights),
    hi = Math.max(...heights);
  const levels = [
    [50, 103, 95],
    [115, 163, 139],
    [187, 201, 154],
    [221, 197, 140],
    [184, 137, 97],
    [151, 107, 81],
  ];
  const initialAngle = -0.42,
    exaggeration = 10;
  const features =
    window.TRACE_OVERLAY?.crs === data.crs ? window.TRACE_OVERLAY.features : [];
  const city = features.find((f) => f.type === "point" && f.name === "Атбасар");
  const profileRow = city
    ? Math.round((data.north - city.coordinates[1]) / step)
    : null;
  const hasProfile =
    Number.isInteger(profileRow) && profileRow >= 0 && profileRow < ny;
  let angle = initialAngle,
    mode = "iso",
    selected = null,
    frame = 0,
    drag = null;
  let zoom, centerX, centerY, cs, sn, W, H;
  const fmt = (n) => n.toLocaleString("ru-RU", { maximumFractionDigits: 1 });
  const at = (x, y) =>
    heights[
      Math.max(0, Math.min(ny - 1, y)) * nx + Math.max(0, Math.min(nx - 1, x))
    ];
  const colors = heights.map((z, i) => {
    const u = ((z - lo) / (hi - lo || 1)) * (levels.length - 1),
      a = Math.min(levels.length - 2, Math.floor(u)),
      f = u - a;
    const x = i % nx,
      y = Math.floor(i / nx);
    const shade = Math.max(
      0.74,
      Math.min(
        1.2,
        1 + 0.019 * (at(x + 1, y) - at(x - 1, y) + at(x, y + 1) - at(x, y - 1)),
      ),
    );
    return levels[a].map(
      (v, k) => (v * (1 - f) + levels[a + 1][k] * f) * shade,
    );
  });
  function raw(x, y, z) {
    const e = (x - (nx - 1) / 2) * step,
      south = (y - (ny - 1) / 2) * step;
    if (mode === "plan") return [e, south];
    return [
      cs * e - sn * south,
      0.52 * (sn * e + cs * south) - (z - lo) * exaggeration * 0.854,
    ];
  }
  function project(x, y, z) {
    const [u, v] = raw(x, y, z);
    return [centerX + u * zoom, centerY + v * zoom];
  }
  function chartText(str, x, y, size = 13, align = "left") {
    ctx.font = "600 " + size + "px system-ui,sans-serif";
    ctx.textAlign = align;
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#fffef4";
    ctx.lineWidth = 3.5;
    ctx.strokeText(str, x, y);
    ctx.fillStyle = "#173e38";
    ctx.fillText(str, x, y);
  }
  function poly(points, fill, stroke, width = 1) {
    ctx.beginPath();
    points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    if (fill) {
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = width;
      ctx.stroke();
    }
  }
  function interpolate(x, y) {
    x = Math.max(0, Math.min(nx - 1, x));
    y = Math.max(0, Math.min(ny - 1, y));
    const i = Math.floor(x),
      j = Math.floor(y),
      fx = x - i,
      fy = y - j;
    return (
      (1 - fy) * ((1 - fx) * at(i, j) + fx * at(i + 1, j)) +
      fy * ((1 - fx) * at(i, j + 1) + fx * at(i + 1, j + 1))
    );
  }
  function gridProject(x, y) {
    return project(x, y, interpolate(x, y));
  }
  function overlay() {
    const local = ([e, n]) => [(e - data.west) / step, (data.north - n) / step];
    for (const f of features.filter((f) => f.type === "line")) {
      const path = f.coordinates.map(local);
      const projected = path.map(([x, y]) => gridProject(x, y));
      poly(projected, null, "#f4f1d8", 4);
      poly(projected, null, "#185782", 2.3);
      const candidates = path
        .map(([x, y], i) => ({ x, y, i }))
        .filter((p) => p.x >= 4 && p.x < nx - 4 && p.y > 4 && p.y < ny - 4);
      const river = candidates[Math.floor(candidates.length * 0.22)];
      if (river) {
        const [x, y] = projected[river.i];
        chartText(f.name, x - 5, y - 6, 12, "right");
      }
    }
    for (const f of features.filter((f) => f.type === "point")) {
      const [x, y] = gridProject(...local(f.coordinates));
      ctx.beginPath();
      ctx.arc(x, y, 4, 0, 2 * Math.PI);
      ctx.fillStyle = "#173e38";
      ctx.fill();
      ctx.strokeStyle = "white";
      ctx.lineWidth = 2;
      ctx.stroke();
      chartText(f.name, x + 7, y + 14, 14);
    }
  }
  function draw() {
    frame = 0;
    W = canvas.clientWidth;
    H = canvas.clientHeight;
    if (!W || !H) return;
    // Rasterize at logical pixels; geometry and annotations use the same pixel space.
    canvas.width = W;
    canvas.height = H;
    cs = Math.cos(angle);
    sn = Math.sin(angle);
    const vertices = heights.map((z, i) => raw(i % nx, Math.floor(i / nx), z));
    const us = vertices.map((v) => v[0]),
      vs = vertices.map((v) => v[1]);
    const u0 = Math.min(...us),
      u1 = Math.max(...us),
      v0 = Math.min(...vs),
      v1 = Math.max(...vs);
    const margin = W < 500 ? 15 : 36;
    zoom = Math.min((W - 2 * margin) / (u1 - u0), (H - 68) / (v1 - v0));
    centerX = W / 2 - ((u0 + u1) * zoom) / 2;
    centerY = H / 2 - 4 - ((v0 + v1) * zoom) / 2;
    const pts = vertices.map(([x, y]) => [
      centerX + x * zoom,
      centerY + y * zoom,
    ]);
    const image = ctx.createImageData(W, H),
      pix = image.data;
    // The painter traverses rows and columns from the far edge to the near edge.
    function triangle(a, b, c) {
      const [ax, ay] = pts[a],
        [bx, by] = pts[b],
        [cx, cy] = pts[c];
      const dx = bx - ax,
        dy = by - ay,
        ex = cx - ax,
        ey = cy - ay,
        det = dx * ey - dy * ex;
      if (Math.abs(det) < 0.00001) return;
      const xmin = Math.max(0, Math.floor(Math.min(ax, bx, cx))),
        xmax = Math.min(W - 1, Math.ceil(Math.max(ax, bx, cx)));
      const ymin = Math.max(0, Math.floor(Math.min(ay, by, cy))),
        ymax = Math.min(H - 1, Math.ceil(Math.max(ay, by, cy)));
      const A = colors[a],
        B = colors[b],
        C = colors[c];
      for (let y = ymin; y <= ymax; y++)
        for (let x = xmin; x <= xmax; x++) {
          const px = x + 0.5 - ax,
            py = y + 0.5 - ay;
          const u = (px * ey - py * ex) / det,
            v = (dx * py - dy * px) / det,
            t = 1 - u - v;
          if (u < -0.00001 || v < -0.00001 || t < -0.00001) continue;
          const k = 4 * (y * W + x);
          pix[k] = t * A[0] + u * B[0] + v * C[0];
          pix[k + 1] = t * A[1] + u * B[1] + v * C[1];
          pix[k + 2] = t * A[2] + u * B[2] + v * C[2];
          pix[k + 3] = 255;
        }
    }
    for (let j = 0; j < ny - 1; j++)
      for (let i = 0; i < nx - 1; i++) {
        const y = cs >= 0 ? j : ny - 2 - j,
          x = sn >= 0 ? i : nx - 2 - i,
          a = y * nx + x;
        triangle(a, a + 1, a + nx);
        triangle(a + 1, a + nx + 1, a + nx);
      }
    ctx.putImageData(image, 0, 0);
    if (mode === "iso") {
      const side = (edge, color) => {
        const bottom = edge.map(([x, y]) => project(x, y, lo - 10));
        poly(
          [...edge.map(([x, y]) => gridProject(x, y)), ...bottom.reverse()],
          color,
        );
      };
      side(
        Array.from({ length: nx }, (_, x) => [x, cs >= 0 ? ny - 1 : 0]),
        "#8b9178",
      );
      side(
        Array.from({ length: ny }, (_, y) => [sn >= 0 ? nx - 1 : 0, y]),
        "#717c68",
      );
    } else if (hasProfile && byId("profile").open) {
      const ends = [
        gridProject(0, profileRow),
        gridProject(nx - 1, profileRow),
      ];
      ctx.setLineDash([7, 4]);
      poly(ends, null, "#fffefa", 4);
      poly(ends, null, "#533c37", 2);
      ctx.setLineDash([]);
      chartText("А", ends[0][0] + 5, ends[0][1] - 5);
      chartText("Б", ends[1][0] - 5, ends[1][1] - 5, 13, "right");
    }
    overlay();
    if (selected && mode === "plan") {
      const [x, y] = gridProject(...selected);
      ctx.beginPath();
      ctx.arc(x, y, 6, 0, 2 * Math.PI);
      ctx.lineWidth = 4;
      ctx.strokeStyle = "white";
      ctx.stroke();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#29251c";
      ctx.stroke();
    }
    const ox = 26,
      oy = 40,
      dx = mode === "iso" ? sn : 0,
      dy = mode === "iso" ? -0.52 * cs : -1;
    const len = Math.hypot(dx, dy),
      xx = dx / len,
      yy = dy / len;
    poly(
      [
        [ox + xx * 12, oy + yy * 12],
        [ox - xx * 6 - yy * 4, oy - yy * 6 + xx * 4],
        [ox - xx * 4 + yy * 4, oy - yy * 4 - xx * 4],
      ],
      "#244d43",
    );
    chartText("С", ox, oy - 19, 12, "center");
    if (mode === "plan") {
      const bar = 2000 * zoom;
      poly(
        [
          [18, H - 23],
          [18, H - 18],
          [18 + bar, H - 18],
          [18 + bar, H - 23],
        ],
        null,
        "#244d43",
        2,
      );
      chartText("2 км", 18 + bar / 2, H - 25, 12, "center");
    }
  }
  const schedule = () => {
    if (!frame) frame = requestAnimationFrame(draw);
  };
  function select(x, y) {
    selected = [
      Math.min(nx - 1, Math.max(0, x)),
      Math.min(ny - 1, Math.max(0, y)),
    ];
    const [i, j] = selected,
      out = byId("sample");
    out.textContent =
      "Выбранный узел: " +
      fmt(at(i, j)) +
      " м EGM2008 · " +
      fmt((i * step) / 1000) +
      " км от западного края, " +
      fmt((j * step) / 1000) +
      " км от северного.";
    out.hidden = false;
    schedule();
  }
  function setMode(m) {
    mode = m;
    byId("iso").setAttribute("aria-pressed", String(m === "iso"));
    byId("plan").setAttribute("aria-pressed", String(m === "plan"));
    byId("rotation").hidden = m !== "iso";
    byId("sample").hidden = m !== "plan" || !selected;
    const message =
      m === "iso"
        ? "Вертикальный масштаб увеличен в 10 раз. Чтобы повернуть вид, потяните его в сторону или используйте стрелки."
        : "Север вверху. Выберите точку на плане или перемещайтесь стрелками, чтобы прочитать высоту ближайшего узла.";
    byId("scene-note").textContent = message + " Шаг модели — " + step + " м.";
    canvas.setAttribute(
      "aria-label",
      m === "iso"
        ? "Объёмный вид, поворот стрелками влево и вправо"
        : "План, стрелки выбирают узел модели",
    );
    schedule();
  }
  byId("iso").onclick = () => setMode("iso");
  byId("plan").onclick = () => setMode("plan");
  function rotate(d) {
    angle += d;
    schedule();
  }
  byId("left").onclick = () => rotate(-Math.PI / 8);
  byId("right").onclick = () => rotate(Math.PI / 8);
  byId("reset").onclick = () => {
    angle = initialAngle;
    schedule();
  };
  canvas.addEventListener("pointerdown", (e) => {
    if (mode === "plan") {
      const r = canvas.getBoundingClientRect(),
        x = Math.round(
          (e.clientX - r.left - centerX) / zoom / step + (nx - 1) / 2,
        );
      const y = Math.round(
        (e.clientY - r.top - centerY) / zoom / step + (ny - 1) / 2,
      );
      if (x >= 0 && x < nx && y >= 0 && y < ny) select(x, y);
    } else {
      drag = { x: e.clientX, angle };
      canvas.setPointerCapture(e.pointerId);
    }
  });
  canvas.addEventListener("pointermove", (e) => {
    if (drag) {
      angle = drag.angle + (e.clientX - drag.x) * 0.008;
      schedule();
    }
  });
  canvas.addEventListener("lostpointercapture", () => {
    drag = null;
  });
  canvas.addEventListener("keydown", (e) => {
    const moves = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
    };
    if (!moves[e.key]) return;
    const [dx, dy] = moves[e.key];
    if (mode === "iso") {
      if (!dx) return;
      rotate((dx * Math.PI) / 8);
    } else {
      const [x, y] = selected || [Math.floor(nx / 2), Math.floor(ny / 2)];
      select(x + dx, y + dy);
    }
    e.preventDefault();
  });
  // Profile is sampled at the same grid nodes as the north-up plan.
  if (hasProfile) {
    const profile = byId("profile"),
      row = heights.slice(profileRow * nx, (profileRow + 1) * nx);
    const pmin = Math.floor(Math.min(...row) / 10) * 10,
      pmax = Math.ceil(Math.max(...row) / 10) * 10;
    const points = row
      .map(
        (h, i) =>
          (51 + (i / (nx - 1)) * 320).toFixed(1) +
          "," +
          (105 - ((h - pmin) / (pmax - pmin)) * 75).toFixed(1),
      )
      .join(" ");
    byId("profile-chart").innerHTML =
      '<svg viewBox="0 0 410 140" role="img" aria-label="Профиль поверхности: от ' +
      fmt(Math.min(...row)) +
      " до " +
      fmt(Math.max(...row)) +
      ' метров EGM2008"><g fill="#4d625a" font-size="11" font-family="system-ui"><text x="3" y="17">м EGM2008</text><text x="20" y="34">' +
      pmax +
      '</text><text x="20" y="108">' +
      pmin +
      '</text><text x="48" y="125">0</text><text x="371" y="125" text-anchor="end">' +
      fmt(((nx - 1) * step) / 1000) +
      ' км</text></g><path d="M51 30H371 M51 105H371" stroke="#bcc9be"/><polygon points="51,105 ' +
      points +
      ' 371,105" fill="#dbe9d6"/><polyline points="' +
      points +
      '" fill="none" stroke="#226755" stroke-width="2"/></svg>';
    profile.hidden = false;
    profile.addEventListener("toggle", () => {
      if (profile.open) setMode("plan");
      else schedule();
    });
  }
  canvas.hidden = false;
  canvas.tabIndex = 0;
  byId("preview").hidden = true;
  byId("modes").hidden = false;
  setMode("iso");
  new ResizeObserver(schedule).observe(canvas);
})();
