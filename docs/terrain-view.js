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
    mode = "plan",
    selected = null,
    frame = 0,
    drag = null;
  let zoom, centerX, centerY, cs, sn, W, H;
  const elevation = new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  const distance = new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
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
  const urban =
    window.TRACE_CITY?.crs === data.crs
      ? window.TRACE_CITY
      : { lines: [], labels: [] };
  const local = ([e, n]) => [(e - data.west) / step, (data.north - n) / step];
  const streets = urban.lines.map((line) => ({
    kind: line.kind,
    grid: line.xy.map(local),
  }));
  const profileIndex = byId("profile-index");
  let sectionX = city
    ? Math.max(0, Math.min(nx - 1, Math.round(local(city.coordinates)[0])))
    : 0;
  function drawStreets() {
    const minor = W < 480 ? 0.48 : 0.85;
    for (const kind of ["street", "major", "rail"]) {
      const roads = streets.filter((road) => road.kind === kind);
      const paths = roads.map((road) =>
        road.grid.map(([x, y]) => gridProject(x, y)),
      );
      if (kind === "street") {
        paths.forEach((path) => poly(path, null, "#f8f3e4", minor));
      } else if (kind === "major") {
        paths.forEach((path) => poly(path, null, "#897b64", 2.4));
        paths.forEach((path) => poly(path, null, "#ffedc6", 1.55));
      } else {
        paths.forEach((path) => poly(path, null, "#faf4e9", 2.8));
        ctx.setLineDash([4, 2.6]);
        paths.forEach((path) => poly(path, null, "#4b4051", 1.8));
        ctx.setLineDash([]);
      }
    }
  }
  function urbanLabels(labelBoxes) {
    if (!city) return;
    const [cityX, cityY] = gridProject(...local(city.coordinates));
    const boxes = [
      ...labelBoxes,
      [cityX - 5, cityY - 6, cityX + 75, cityY + 18],
    ];
    if (hasProfile) {
      const [x, y] = gridProject(sectionX, profileRow);
      boxes.push([x - 8, y - 8, x + 8, y + 8]);
      for (const i of [0, nx - 1]) {
        const [ex, ey] = gridProject(i, profileRow);
        boxes.push([ex - 9, ey - 24, ex + 9, ey - 2]);
      }
    }
    let count = 0;
    // Only use verified labels. Avoid collisions with the city and other labels.
    const limit = W < 480 ? 2 : 4;
    for (const label of urban.labels) {
      if (count >= limit) break;
      const [x, y] = gridProject(...local(label.xy));
      ctx.font = "600 11px system-ui,sans-serif";
      const width = ctx.measureText(label.name).width;
      const positions =
        label.kind === "rail"
          ? [
              [-width / 2 - 9, 21],
              [-width / 2 - 9, -9],
              [width / 2 + 9, 20],
            ]
          : [[0, -3]];
      for (const [dx, dy] of positions) {
        const tx = x + dx,
          ty = y + dy;
        const box = [tx - width / 2 - 3, ty - 13, tx + width / 2 + 3, ty + 2];
        if (
          box[0] < 2 ||
          box[2] > W - 2 ||
          box[1] < 3 ||
          box[3] > H - 4 ||
          boxes.some(
            (b) =>
              box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1],
          )
        )
          continue;
        if (label.kind === "rail") {
          const leader = [
            [x, y],
            [x + Math.sign(dx) * 7, ty - 4],
          ];
          poly(leader, null, "#fffdf1", 3.2);
          poly(leader, null, "#493f4c", 1);
          ctx.fillStyle = "#493f4c";
          ctx.fillRect(x - 2, y - 2, 4, 4);
        }
        chartText(label.name, tx, ty, 11, "center");
        boxes.push(box);
        count++;
        break;
      }
    }
  }
  function sectionLine() {
    const line = Array.from({ length: nx }, (_, i) =>
      gridProject(i, profileRow),
    );
    poly(line, null, "#fff5dc", 2.9);
    ctx.setLineDash([7, 4]);
    poly(line, null, "#8c3a27", 1.8);
    ctx.setLineDash([]);
    for (const [i, label] of [
      [0, "А"],
      [nx - 1, "Б"],
    ]) {
      const [x, y] = line[i];
      chartText(label, x, y - 7, 14, "center");
    }
    const [x, y] = line[sectionX];
    ctx.beginPath();
    ctx.arc(x, y, 5.5, 0, 2 * Math.PI);
    ctx.fillStyle = "#a14329";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#fff";
    ctx.stroke();
  }
  function overlay() {
    const labelBoxes = [];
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
        labelBoxes.push([
          x - 8 - ctx.measureText(f.name).width,
          y - 22,
          x - 2,
          y - 3,
        ]);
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
    return labelBoxes;
  }
  const satelliteImage = byId("satellite-image");
  let useSatellite = false;
  let imageReady = false;
  let photographicSurface = null;
  let photographKey = "";
  function changeLayer(on) {
    if (on && !imageReady) return;
    useSatellite = on;
    byId("satellite").setAttribute("aria-pressed", String(on));
    byId("heights").setAttribute("aria-pressed", String(!on));
    byId("height-key").hidden = on;
    byId("satellite-key").hidden = !on;
    schedule();
  }
  function imageLoaded() {
    const bounds = satelliteImage.dataset.bounds.split(",").map(Number);
    const expected = [
      data.west,
      data.north - (ny - 1) * step,
      data.west + (nx - 1) * step,
      data.north,
    ];
    if (
      satelliteImage.dataset.crs !== data.crs ||
      bounds.length !== 4 ||
      !expected.every((v, i) => v === bounds[i]) ||
      satelliteImage.naturalWidth !==
        Number(satelliteImage.getAttribute("width")) ||
      satelliteImage.naturalHeight !==
        Number(satelliteImage.getAttribute("height"))
    )
      return;
    imageReady = true;
    byId("layers").hidden = false;
  }
  byId("satellite").onclick = () => changeLayer(true);
  byId("heights").onclick = () => changeLayer(false);
  satelliteImage.addEventListener("load", imageLoaded);
  if (satelliteImage.complete && satelliteImage.naturalWidth) imageLoaded();

  // Drape native image pixels over the same two triangles as each DEM cell.
  // drawImage works for local files as well, without reading protected canvas pixels.
  function texturedSurface(projected) {
    const key = [mode, angle, W, H].join("/");
    if (photographicSurface && photographKey === key)
      return photographicSurface;
    const layer = document.createElement("canvas");
    layer.width = W;
    layer.height = H;
    const painter = layer.getContext("2d");
    if (mode === "plan") {
      const [x, y] = projected[0],
        [xEnd, yEnd] = projected[projected.length - 1];
      painter.drawImage(satelliteImage, x, y, xEnd - x, yEnd - y);
    } else {
      const du = satelliteImage.naturalWidth / (nx - 1),
        dv = satelliteImage.naturalHeight / (ny - 1);
      function paintTriangle(x, y, p, q, r, reversed) {
        // The second triangle uses the cell's southeast corner and reversed texture axes.
        const sign = reversed ? -1 : 1;
        const au = (q[0] - p[0]) / (sign * du),
          bu = (q[1] - p[1]) / (sign * du);
        const av = (r[0] - p[0]) / (sign * dv),
          bv = (r[1] - p[1]) / (sign * dv);
        const sx = (x + (reversed ? 1 : 0)) * du,
          sy = (y + (reversed ? 1 : 0)) * dv;
        painter.save();
        painter.beginPath();
        const cx = (p[0] + q[0] + r[0]) / 3,
          cy = (p[1] + q[1] + r[1]) / 3;
        // A subpixel overlap covers antialiasing at shared internal edges.
        for (const [i, v] of [p, q, r].entries()) {
          const vx = v[0] - cx,
            vy = v[1] - cy,
            length = Math.hypot(vx, vy) || 1;
          const px = v[0] + (0.62 * vx) / length,
            py = v[1] + (0.62 * vy) / length;
          if (i === 0) painter.moveTo(px, py);
          else painter.lineTo(px, py);
        }
        painter.closePath();
        painter.clip();
        painter.setTransform(
          au,
          bu,
          av,
          bv,
          p[0] - au * sx - av * sy,
          p[1] - bu * sx - bv * sy,
        );
        const l = Math.max(0, x * du - 1),
          t = Math.max(0, y * dv - 1);
        const w = Math.min(satelliteImage.naturalWidth, (x + 1) * du + 1) - l;
        const h = Math.min(satelliteImage.naturalHeight, (y + 1) * dv + 1) - t;
        painter.drawImage(satelliteImage, l, t, w, h, l, t, w, h);
        painter.restore();
      }
      for (let j = 0; j < ny - 1; j++)
        for (let i = 0; i < nx - 1; i++) {
          const y = cs >= 0 ? j : ny - 2 - j,
            x = sn >= 0 ? i : nx - 2 - i,
            a = y * nx + x;
          paintTriangle(
            x,
            y,
            projected[a],
            projected[a + 1],
            projected[a + nx],
            false,
          );
          paintTriangle(
            x,
            y,
            projected[a + nx + 1],
            projected[a + nx],
            projected[a + 1],
            true,
          );
        }
    }
    photographicSurface = layer;
    photographKey = key;
    return layer;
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
    const margin = W < 500 ? 12 : 18;
    zoom = Math.min(
      (W - 2 * margin) / (u1 - u0),
      (H - (mode === "plan" ? 24 : 50)) / (v1 - v0),
    );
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
    if (useSatellite) {
      ctx.drawImage(texturedSurface(pts), 0, 0);
    } else {
      for (let j = 0; j < ny - 1; j++)
        for (let i = 0; i < nx - 1; i++) {
          const y = cs >= 0 ? j : ny - 2 - j,
            x = sn >= 0 ? i : nx - 2 - i,
            a = y * nx + x;
          triangle(a, a + 1, a + nx);
          triangle(a + 1, a + nx + 1, a + nx);
        }
      ctx.putImageData(image, 0, 0);
    }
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
    }
    drawStreets();
    const labelBoxes = overlay();
    if (hasProfile) sectionLine();
    urbanLabels(labelBoxes);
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
      elevation.format(at(i, j)) +
      " м EGM2008 · " +
      distance.format((i * step) / 1000) +
      " км от западного края, " +
      distance.format((j * step) / 1000) +
      " км от северного.";
    out.hidden = false;
    if (hasProfile && j === profileRow) changeSection(i);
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
      if (x >= 0 && x < nx && y >= 0 && y < ny) {
        if (hasProfile && Math.abs(y - profileRow) * step * zoom < 12) {
          changeSection(x);
          selected = null;
        } else select(x, y);
      }
    } else {
      if (hasProfile) {
        const bounds = canvas.getBoundingClientRect();
        let nearest = null,
          distance = 12;
        for (let i = 0; i < nx; i++) {
          const [x, y] = gridProject(i, profileRow);
          const d = Math.hypot(
            e.clientX - bounds.left - x,
            e.clientY - bounds.top - y,
          );
          if (d < distance) {
            distance = d;
            nearest = i;
          }
        }
        if (nearest !== null) changeSection(nearest);
      }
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
  const chartX = (i) => 36 + (i / (nx - 1)) * 242;
  const sectionRow = hasProfile
    ? heights.slice(profileRow * nx, (profileRow + 1) * nx)
    : [];
  const bottom = Math.floor(Math.min(...sectionRow) / 10) * 10;
  const top = Math.ceil(Math.max(...sectionRow) / 10) * 10;
  const chartY = (z) => 87 - ((z - bottom) / (top - bottom || 1)) * 58;
  function changeSection(i) {
    selected = null;
    byId("sample").hidden = true;
    sectionX = Math.min(nx - 1, Math.max(0, Math.round(i)));
    profileIndex.value = sectionX;
    const z = sectionRow[sectionX],
      x = chartX(sectionX),
      y = chartY(z);
    byId("profile-point").setAttribute("cx", x);
    byId("profile-point").setAttribute("cy", y);
    byId("profile-guide").setAttribute("d", `M${x} 24V87`);
    const reading = `${distance.format((sectionX * step) / 1000)} км от А · ${elevation.format(z)} м EGM2008`;
    byId("profile-value").textContent = reading;
    profileIndex.setAttribute("aria-valuetext", reading);
    schedule();
  }
  if (hasProfile) {
    const coordinates = sectionRow
      .map((z, i) => chartX(i).toFixed(1) + "," + chartY(z).toFixed(1))
      .join(" ");
    const graph = byId("profile-chart");
    graph.innerHTML = `<svg viewBox="0 0 290 115" role="img" aria-label="Разрез А–Б. Высоты от ${elevation.format(Math.min(...sectionRow))} до ${elevation.format(Math.max(...sectionRow))} метров EGM2008.">
      <g fill="#4d625a" font-family="system-ui" font-size="10"><text x="2" y="13">м EGM2008</text><text x="6" y="33">${top}</text><text x="6" y="91">${bottom}</text><text x="36" y="105">А · 0</text><text x="278" y="105" text-anchor="end">${distance.format(((nx - 1) * step) / 1000)} км · Б</text></g>
      <path d="M36 29H278 M36 87H278" stroke="#bac8bb"/><polygon points="36,87 ${coordinates} 278,87" fill="#dbe7d4"/><polyline points="${coordinates}" fill="none" stroke="#286655" stroke-width="2"/>
      <path id="profile-guide" stroke="#914229" stroke-dasharray="3 2"/><circle id="profile-point" r="4.4" fill="#a14329" stroke="white" stroke-width="1.5"/></svg>`;
    const svg = graph.querySelector("svg");
    svg.addEventListener("pointerdown", (event) => {
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(
        svg.getScreenCTM().inverse(),
      );
      changeSection(((point.x - 36) / 242) * (nx - 1));
    });
    profileIndex.max = nx - 1;
    profileIndex.addEventListener("input", () =>
      changeSection(Number(profileIndex.value)),
    );
    byId("profile").hidden = false;
    changeSection(sectionX);
  }
  canvas.hidden = false;
  canvas.tabIndex = 0;
  byId("preview").hidden = true;
  byId("modes").hidden = false;
  setMode("plan");
  new ResizeObserver(schedule).observe(canvas);
})();
