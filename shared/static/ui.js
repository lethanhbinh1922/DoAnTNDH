/* Hàm giao diện dùng chung cho trang Cloud và Edge. Không phụ thuộc thư viện ngoài. */
const UI = (() => {
  const esc = (s) =>
    String(s ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  const $ = (id) => document.getElementById(id);

  /* ---------- Cập nhật DOM tại chỗ ----------
   * Trang tự làm mới mỗi 2–3 giây. Gán innerHTML sẽ xoá focus, vùng bôi đen và lựa chọn của người dùng,
   * nên ở đây chỉ sửa những chỗ thật sự thay đổi. Phần tử có data-key được ghép theo khoá, để nút đang
   * được focus không âm thầm trỏ sang dòng khác khi có dòng mới chen vào.
   */
  const lastHtml = new WeakMap();
  const KEEP = new Set(["open", "value"]); // trạng thái do người dùng giữ

  function syncAttrs(from, to) {
    for (const a of [...from.attributes]) {
      if (!to.hasAttribute(a.name) && !KEEP.has(a.name)) from.removeAttribute(a.name);
    }
    for (const a of to.attributes) {
      if (from.getAttribute(a.name) !== a.value) from.setAttribute(a.name, a.value);
    }
  }

  const keyOf = (n) => (n.nodeType === 1 ? n.getAttribute("data-key") : null);

  function syncChildren(from, to) {
    const keyed = new Map();
    for (const c of from.children) if (keyOf(c)) keyed.set(keyOf(c), c);
    let cur = from.firstChild;
    for (const next of [...to.childNodes]) {
      const k = keyOf(next);
      let match = null;
      if (k) match = keyed.get(k) || null;
      else if (cur && !keyOf(cur) && cur.nodeType === next.nodeType && cur.nodeName === next.nodeName) match = cur;
      if (!match || match.nodeName !== next.nodeName) {
        from.insertBefore(next, cur);
        continue;
      }
      if (k) keyed.delete(k);
      if (match === cur) cur = cur.nextSibling;
      else from.insertBefore(match, cur);
      if (match.nodeType === 1) {
        syncAttrs(match, next);
        syncChildren(match, next);
      } else if (match.nodeValue !== next.nodeValue) match.nodeValue = next.nodeValue;
    }
    while (cur) {
      const after = cur.nextSibling;
      cur.remove();
      cur = after;
    }
  }

  function morph(el, html) {
    if (!el || lastHtml.get(el) === html) return;
    const active = document.activeElement;
    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    syncChildren(el, tpl.content);
    lastHtml.set(el, html);
    if (active && active !== document.activeElement && el.contains(active)) active.focus({ preventScroll: true });
  }

  /* Cập nhật <select> mà không đổi lựa chọn hiện tại, nếu lựa chọn đó còn tồn tại. */
  function fillSelect(sel, options, fallback) {
    const before = sel.value;
    morph(
      sel,
      options.map((o) => `<option data-key="${esc(o.value)}" value="${esc(o.value)}">${esc(o.label)}</option>`).join("")
    );
    const has = (v) => options.some((o) => String(o.value) === String(v));
    const want = has(before) && sel.dataset.touched ? before : has(fallback) ? fallback : before;
    if (has(want) && sel.value !== String(want)) sel.value = want;
  }

  /* ---------- Định dạng ---------- */
  // Máy chủ lưu giờ UTC và có chỗ không ghi múi giờ: hiểu là UTC rồi hiển thị theo giờ máy người xem.
  const toDate = (v) => {
    if (v instanceof Date) return v;
    if (!v) return null;
    const s = String(v);
    const d = new Date(/(Z|[+-]\d\d:?\d\d)$/.test(s) ? s : `${s}Z`);
    return Number.isNaN(d.getTime()) ? null : d;
  };
  const fClock = new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  const fDay = new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit" });
  const clock = (v) => {
    const d = toDate(v);
    return d ? fClock.format(d) : "–";
  };
  const time = (v) => {
    const d = toDate(v);
    if (!d) return "–";
    const day = d.toDateString() === new Date().toDateString() ? "" : ` <span class="muted">${fDay.format(d)}</span>`;
    return `<time class="nowrap" datetime="${d.toISOString()}">${fClock.format(d)}${day}</time>`;
  };
  const num = (v, d = 0) => (v === null || v === undefined || Number.isNaN(Number(v)) ? "–" : Number(v).toFixed(d).replace(/^-/, "−"));
  const pct = (v, d = 1) => (num(v, d) === "–" ? "–" : `${num(v, d)}%`);

  /* ---------- Từ vựng trạng thái (một cách gọi cho mọi trang) ---------- */
  const LEVEL = {
    HEALTHY: { tone: "ok", text: "An toàn" },
    DEFENDING: { tone: "warn", text: "Đang giữ luật chặn" },
    UNDER_ATTACK: { tone: "bad", text: "Đang bị tấn công" },
    ISOLATED: { tone: "bad", text: "Đã cô lập" },
    RECOVERING: { tone: "warn", text: "Đang khôi phục" },
  };
  const INCIDENT = {
    OPEN: { tone: "bad", text: "Mới nhận" },
    ANALYZED: { tone: "warn", text: "Chờ gán nhãn" },
    LABELED: { tone: "warn", text: "Chờ huấn luyện" },
    RETRAINED: { tone: "warn", text: "Chờ triển khai" },
    DEPLOYED: { tone: "warn", text: "Chờ khôi phục" },
    RESOLVED: { tone: "ok", text: "Đã khắc phục" },
  };
  const TRIGGER = {
    SERVICE_EXHAUSTION: "Cạn kết nối dịch vụ",
    BODY_BUFFER_EXHAUSTION: "Cạn bộ đệm POST",
    AUTH_LOCKOUT: "Tài khoản bị khoá",
    AUTH_COMPROMISED: "Tài khoản bị chiếm",
    RESOURCE_SATURATION: "Quá tải tài nguyên",
    ENDPOINT_ENUMERATION_ABUSE: "Dò quét đường dẫn",
    APP_INJECTION_PROBE: "Dò lỗi tiêm mã",
    HTTP_COMPUTE_FLOOD: "Ngập yêu cầu HTTP",
    ZERODAY_ANOMALY: "Bất thường chưa biết",
  };
  const DOMAIN = { smart_home: "Smart Home", smart_factory: "Smart Factory", smart_hospital: "Smart Hospital" };
  const domain = (d) => DOMAIN[d] || d || "";
  const trigger = (t) => TRIGGER[t] || t || "–";
  // Lớp lạ được máy chủ ghi là Unknown_OOD hoặc Unknown_OOD (Slowloris?)
  const plain = (s) => String(s ?? "").replaceAll("_", " ");
  const className = (c) => {
    const s = String(c || "–");
    return s.startsWith("INCIDENT:") ? `Sự cố: ${trigger(s.slice(9)).toLowerCase()}` : s.replace(/^Unknown_OOD/, "Chưa biết");
  };

  function levelOf(status, telemetry) {
    const t = telemetry || {};
    if (status === "RECOVERING") return "RECOVERING";
    return status === "AFFECTED_ISOLATED" ? "ISOLATED" : t.alert_level || ((t.active_mitigations || []).length > 0 ? "DEFENDING" : "HEALTHY");
  }

  const badge = (tone, text, mark = false) =>
    `<span class="badge"${tone ? ` data-tone="${tone}"` : ""}>${mark ? '<span class="mark" aria-hidden="true"></span>' : ""}${esc(text)}</span>`;
  const statusBadge = (map, key) => {
    const s = map[key] || { tone: "", text: key || "–" };
    return badge(s.tone, s.text, true);
  };
  const note = (tone, html, actions = "") =>
    `<div class="note" data-tone="${tone}"><div>${html}</div>${actions ? `<div class="actions">${actions}</div>` : ""}</div>`;
  const empty = (title, hintHtml = "") => `<div class="empty"><strong>${esc(title)}</strong>${hintHtml}</div>`;
  const emptyRow = (cols, title, hintHtml = "") => `<tr><td colspan="${cols}">${empty(title, hintHtml)}</td></tr>`;

  /* ---------- Thanh mức ---------- */
  function meter(label, text, value, warn = 60, crit = 80) {
    const v = Math.max(0, Math.min(100, Number(value) || 0));
    const tone = v >= crit ? "bad" : v >= warn ? "warn" : "";
    const word = tone === "bad" ? " · quá tải" : tone === "warn" ? " · cao" : "";
    return `
      <div class="meter" data-tone="${tone}">
        <div class="meter-label"><span class="muted">${esc(label)}</span><span>${esc(text)}${word}</span></div>
        <div class="meter-track" aria-hidden="true"><div class="meter-fill" style="width:${v}%"></div></div>
      </div>`;
  }

  function gatewayMeters(t) {
    return (
      meter("Kết nối TCP", `${t.conn_pool_active || 0}/${t.conn_pool_max || 24} (${num(t.conn_pool_pct || 0)}%)`, t.conn_pool_pct) +
      meter("Bộ đệm POST", `${t.body_buffer_active || 0}/${t.body_buffer_max || 16} (${num(t.body_buffer_pct || 0)}%)`, t.body_buffer_pct) +
      meter("Gói UDP bị rớt", `${num(t.telemetry_drop_pct || 0, 1)}% (hàng đợi ${t.udp_queue_depth || 0}/${t.udp_queue_max || 128})`, t.telemetry_drop_pct, 15, 35) +
      meter("CPU của gateway", `${num(t.cpu_load_pct || 0)}%`, t.cpu_load_pct, 70, 90)
    );
  }

  function gatewayCounters(t) {
    const item = (name, value, tone = "") => `<div><dt>${name}</dt><dd${tone ? ` data-tone="${tone}"` : ""}>${value}</dd></div>`;
    return `
      <dl class="facts inset">
        ${item("HTTP 200", t.http_200_count || 0)}
        ${item("HTTP 503", t.http_503_count || 0, (t.http_503_rate || 0) > 0 ? "bad" : "")}
        ${item("Đăng nhập", t.account_locked ? "Đang khoá (423)" : "Bình thường", t.account_locked ? "bad" : "")}
        ${item("Lỗi 404 / 5 giây", t.http_404_5s || 0)}
        ${item("Tiêm mã / 5 giây", t.injection_hits_5s || 0, (t.injection_hits_5s || 0) > 0 ? "bad" : "")}
        ${item("Lượt đã chặn", t.mitigated_total || 0)}
      </dl>`;
  }

  /* ---------- Đồ thị giải thích XAI ----------
   * Trái: nguồn tấn công. Giữa: gateway đích. Phải: thiết bị nền.
   * Cloud chỉ nhận mã băm HMAC; Edge có thêm display_label (IP đã che).
   */
  const LEGEND = `
    <ul class="legend">
      <li><svg width="16" height="16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="#b91c1c" stroke="#fca5a5"/><path d="M8 4v5M8 11.5v.5" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>Nguồn tấn công</li>
      <li><svg width="16" height="16" aria-hidden="true"><rect x="1" y="1" width="14" height="14" rx="4" fill="#075985" stroke="#7dd3fc"/></svg>Gateway đích</li>
      <li><svg width="16" height="16" aria-hidden="true"><circle cx="8" cy="8" r="5" fill="#475569" stroke="#a5b3c9"/></svg>Thiết bị nền</li>
      <li><svg width="26" height="10" aria-hidden="true"><path d="M1 5h18" stroke="#ef4444" stroke-width="3"/><path d="M18 0l8 5-8 5z" fill="#ef4444"/></svg>Luồng trọng yếu</li>
      <li><svg width="26" height="10" aria-hidden="true"><path d="M1 5h24" stroke="#8494ab" stroke-width="1.5" stroke-dasharray="4 3"/></svg>Luồng nền</li>
    </ul>`;

  function graph(sub, id) {
    const nodes = (sub && sub.nodes) || [];
    if (nodes.length === 0) return "";
    const W = 560;
    const suspects = nodes.filter((n) => n.role === "suspect_src");
    const hubs = nodes.filter((n) => n.role === "target_hub");
    const peers = nodes.filter((n) => n.role !== "suspect_src" && n.role !== "target_hub");
    const twoLine = nodes.some((n) => n.display_label);
    const GAP = { s: twoLine ? 100 : 88, h: twoLine ? 100 : 88, p: 46 };
    const H = Math.max(220, suspects.length * GAP.s + 24, hubs.length * GAP.h + 24, peers.length * GAP.p + 28);
    const pos = {};
    const place = (list, x, gap) => list.forEach((n, i) => (pos[n.id] = { x, y: H / 2 + (i - (list.length - 1) / 2) * gap }));
    place(suspects, 82, GAP.s);
    place(hubs, 330, GAP.h);
    place(peers, 492, GAP.p);

    const R = (n) => (n.role === "suspect_src" ? 17 : n.role === "target_hub" ? 21 : 9);
    const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
    const f = (v) => v.toFixed(1);
    const tags = [];
    const edges = ((sub && sub.edges) || [])
      .map((e) => {
        const s = pos[e.source];
        const t = pos[e.target];
        if (!s || !t || e.source === e.target) return "";
        const dx = t.x - s.x;
        const dy = t.y - s.y;
        const dist = Math.hypot(dx, dy) || 1;
        const back = (sub.edges || []).some((o) => o.source === e.target && o.target === e.source);
        const crosses = hubs.some((h) => {
          if (h.id === e.source || h.id === e.target) return false;
          const p = pos[h.id];
          const k = ((p.x - s.x) * dx + (p.y - s.y) * dy) / (dist * dist);
          return k > 0.05 && k < 0.95 && Math.hypot(s.x + k * dx - p.x, s.y + k * dy - p.y) < 34;
        });
        // Cùng cột thì uốn sang bên, đi ngang gateway khác thì vòng qua, có chiều ngược lại thì tách đôi
        const bend = dx === 0 ? (suspects.length ? -60 : 90) * Math.sign(dy) : crosses ? 64 : back ? 16 : 0;
        const c = { x: (s.x + t.x) / 2 + (dy / dist) * -bend, y: (s.y + t.y) / 2 + (dx / dist) * bend };
        const cut = (p, r) => {
          const d = Math.hypot(c.x - p.x, c.y - p.y) || 1;
          return { x: p.x + ((c.x - p.x) / d) * r, y: p.y + ((c.y - p.y) / d) * r };
        };
        const a = cut(s, R(byId[e.source]) + 2);
        const b = cut(t, R(byId[e.target]) + (e.is_important ? 7 : 5));
        const path = `M${f(a.x)} ${f(a.y)}Q${f(c.x)} ${f(c.y)} ${f(b.x)} ${f(b.y)}`;
        if (!e.is_important) return `<path d="${path}" fill="none" stroke="#8494ab" stroke-width="1.5" stroke-dasharray="4 3" marker-end="url(#bg-${id})"/>`;
        const imp = Number(e.importance || 0);
        const text = `${e.flow_count || 1} luồng · ${e.protocol || "TCP"} · ${imp.toFixed(2)}`;
        const q = (k, p0, p1, p2) => (1 - k) * (1 - k) * p0 + 2 * k * (1 - k) * p1 + k * k * p2;
        tags.push({ text, w: text.length * 7.45 + 12, at: (k) => ({ x: q(k, a.x, c.x, b.x), y: q(k, a.y, c.y, b.y) }) });
        return `<path d="${path}" fill="none" stroke="#ef4444" stroke-width="${f(2 + imp * 2)}" marker-end="url(#atk-${id})"/>`;
      })
      .join("");

    // Đặt nhãn luồng ở chỗ trống: thử nhiều điểm dọc theo đường nối, tránh nút, tên nút và nhãn đã đặt
    const taken = nodes.map((n) => {
      const p = pos[n.id];
      const half = n.role === "suspect_src" || n.role === "target_hub" ? 54 : 48;
      return { x0: p.x - half, x1: p.x + half, y0: p.y - 20, y1: p.y + (n.display_label ? 54 : 38) };
    });
    for (const t of tags) {
      let best = null;
      for (const k of [0.5, 0.42, 0.58, 0.34, 0.66, 0.26, 0.74]) {
        for (const side of [0, -1, 1]) {
          const x = Math.max(t.w / 2 + 4, Math.min(W - t.w / 2 - 4, t.at(k).x + (side * t.w) / 2));
          const y = Math.max(13, Math.min(H - 13, t.at(k).y));
          const box = { x0: x - t.w / 2 - 3, x1: x + t.w / 2 + 3, y0: y - 12, y1: y + 12 };
          let cost = Math.abs(k - 0.5) * 40 + Math.abs(side) * 30;
          for (const o of taken) cost += Math.max(0, Math.min(box.x1, o.x1) - Math.max(box.x0, o.x0)) * Math.max(0, Math.min(box.y1, o.y1) - Math.max(box.y0, o.y0));
          if (!best || cost < best.cost) best = { cost, x, y, box };
        }
      }
      t.x = best.x;
      t.y = best.y;
      taken.push(best.box);
    }
    const tagSvg = tags
      .map(
        (t) => `<g><rect x="${f(t.x - t.w / 2)}" y="${f(t.y - 10)}" width="${f(t.w)}" height="20" rx="4" fill="#2a1019" stroke="#ef4444"/>
        <text class="t-mono t-box" x="${f(t.x)}" y="${f(t.y + 4)}" text-anchor="middle">${esc(t.text)}</text></g>`
      )
      .join("");

    const nodeSvg = nodes
      .map((n) => {
        const p = pos[n.id];
        const name = n.display_label || n.id;
        const hash = n.display_label ? `<text class="t-mono t-muted" x="${p.x}" y="${f(p.y + 48)}" text-anchor="middle">${esc(n.id)}</text>` : "";
        if (n.role === "suspect_src")
          return `<g><circle cx="${p.x}" cy="${f(p.y)}" r="16" fill="#b91c1c" stroke="#fca5a5" stroke-width="2"/>
            <path d="M${p.x} ${f(p.y - 7)}v8M${p.x} ${f(p.y + 6)}v.5" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
            <text class="t-mono" x="${p.x}" y="${f(p.y + 33)}" text-anchor="middle">${esc(name)}</text>${hash}</g>`;
        if (n.role === "target_hub")
          return `<g><rect x="${p.x - 18}" y="${f(p.y - 18)}" width="36" height="36" rx="9" fill="#075985" stroke="#7dd3fc" stroke-width="2"/>
            <text x="${p.x}" y="${f(p.y + 4)}" text-anchor="middle" class="t-box" font-weight="600">GW</text>
            <text class="${n.display_label ? "" : "t-mono"}" x="${p.x}" y="${f(p.y + 34)}" text-anchor="middle">${esc(name)}</text>${hash}</g>`;
        return `<g><circle cx="${p.x}" cy="${f(p.y)}" r="8" fill="#475569" stroke="#a5b3c9" stroke-width="1.5"/>
          <text class="t-mono t-muted" x="${p.x}" y="${f(p.y + 22)}" text-anchor="middle">${esc(n.display_label || n.id.slice(0, 13))}</text></g>`;
      })
      .join("");

    const summary = `Đồ thị giải thích: ${suspects.length} nguồn tấn công, ${hubs.length} gateway đích, ${peers.length} thiết bị nền. ${tags.length} luồng trọng yếu.`;
    return `
      <div class="plot" tabindex="0" role="region" aria-label="Đồ thị giải thích, cuộn ngang được">
        <svg viewBox="0 0 ${W} ${Math.round(H)}" role="img" aria-label="${esc(summary)}">
          <defs>
            <marker id="atk-${id}" viewBox="0 0 10 10" refX="6" refY="5" markerUnits="userSpaceOnUse" markerWidth="13" markerHeight="13" orient="auto"><path d="M0 0L10 5L0 10z" fill="#ef4444"/></marker>
            <marker id="bg-${id}" viewBox="0 0 10 10" refX="6" refY="5" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" orient="auto"><path d="M0 0L10 5L0 10z" fill="#8494ab"/></marker>
          </defs>
          ${edges}${nodeSvg}${tagSvg}
        </svg>
      </div>`;
  }

  function explanation(sub) {
    if (!sub || !sub.explanation_vi) return "";
    const feats = (sub.top_features || []).map((x) => `<li class="badge">${esc(x.label_vi)}: ${esc(x.score_text)}</li>`).join("");
    return `<div><p>${esc(sub.explanation_vi.replace(/[A-Z]+(?:_[A-Z]+)+/g, (m) => (TRIGGER[m] ? `“${TRIGGER[m]}”` : m)))}</p>${feats ? `<ul class="feat-list" aria-label="Đặc trưng nổi bật">${feats}</ul>` : ""}</div>`;
  }

  function xaiMetrics(sub) {
    const item = (name, hint, value) => `<div><dt>${name}</dt><dd>${value}</dd><dd class="small muted" style="font-weight:400">${hint}</dd></div>`;
    return `
      <dl class="facts inset" style="--col:6.5rem">
        ${item("Fidelity+", "Càng cao càng tốt", num(sub.fidelity_plus || 0, 3))}
        ${item("Fidelity−", "Càng thấp càng tốt", num(sub.fidelity_minus || 0, 3))}
        ${item("Sparsity", "Phần cạnh được lược bỏ", pct(sub.sparsity || 0))}
        ${item("Thời gian", `${sub.important_edge_count}/${sub.total_edge_count} cạnh được giữ`, `${num(sub.latency_ms || 0)} ms`)}
      </dl>`;
  }

  /* ---------- Tooltip cho biểu đồ: chuột, chạm và bàn phím ---------- */
  let tipEl = null;
  function showTip(target, x, y) {
    if (!tipEl) {
      tipEl = document.createElement("div");
      tipEl.className = "tip";
      tipEl.setAttribute("aria-hidden", "true");
      document.body.append(tipEl);
    }
    tipEl.textContent = target.getAttribute("data-tip");
    tipEl.hidden = false;
    const r = tipEl.getBoundingClientRect();
    tipEl.style.left = `${Math.max(8, Math.min(innerWidth - r.width - 8, x + 14))}px`;
    tipEl.style.top = `${Math.max(8, Math.min(innerHeight - r.height - 8, y + 14))}px`;
  }
  const hideTip = () => tipEl && (tipEl.hidden = true);
  document.addEventListener("pointermove", (e) => {
    const t = e.target.closest?.("[data-tip]");
    if (t) showTip(t, e.clientX, e.clientY);
    else hideTip();
  });
  document.addEventListener("focusin", (e) => {
    const t = e.target.closest?.("[data-tip]");
    if (!t) return hideTip();
    const r = t.getBoundingClientRect();
    showTip(t, r.left + r.width / 2, r.top + 8);
  });
  document.addEventListener("keydown", (e) => e.key === "Escape" && hideTip());

  /* ---------- Hành động ---------- */
  // Mọi nút hành động khai báo data-do="tên"; dữ liệu nằm trong data-*, không ghép chuỗi vào onclick.
  function actions(map) {
    document.addEventListener("click", (e) => {
      const b = e.target.closest("[data-do]");
      if (b && map[b.dataset.do]) map[b.dataset.do](b.dataset, b);
    });
  }

  async function post(url, body) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) return { ok: true, data };
      const d = data.detail;
      const detail = Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d;
      return { ok: false, error: detail || `Máy chủ trả mã lỗi ${res.status}` };
    } catch (_) {
      return { ok: false, error: "Không kết nối được tới máy chủ. Kiểm tra máy chủ còn chạy rồi thử lại." };
    }
  }

  function confirmBox({ title, body, yes }) {
    return new Promise((resolve) => {
      const d = document.createElement("dialog");
      d.setAttribute("aria-labelledby", "dlg-title");
      d.innerHTML = `<form method="dialog"><h2 id="dlg-title">${esc(title)}</h2><p>${esc(body)}</p>
        <div class="actions"><button class="btn" value="no" autofocus>Huỷ</button><button class="btn" data-kind="danger" value="yes">${esc(yes)}</button></div></form>`;
      d.addEventListener("close", () => {
        d.remove();
        resolve(d.returnValue === "yes");
      });
      document.body.append(d);
      d.showModal();
    });
  }

  /* ---------- Thông báo cho trình đọc màn hình: chỉ đọc khi nội dung đổi ---------- */
  let liveEl = null;
  let lastSaid = "";
  function announce(text) {
    if (!liveEl) {
      liveEl = document.createElement("div");
      liveEl.className = "sr-only";
      liveEl.setAttribute("role", "status");
      document.body.append(liveEl);
    }
    if (text === lastSaid) return;
    lastSaid = text;
    liveEl.textContent = text;
  }

  /* ---------- Dữ liệu trực tiếp ----------
   * Tự tải lại theo chu kỳ, không chồng yêu cầu, và báo rõ khi mất kết nối thay vì giữ số cũ như còn mới.
   */
  let lastOk = null;
  let down = false;
  function paintConnection() {
    const el = $("conn");
    if (!el) return;
    el.dataset.tone = down ? "bad" : "ok";
    const at = lastOk ? clock(lastOk) : null;
    morph(
      el,
      `<span class="mark" aria-hidden="true"></span><span>${
        down ? `Mất kết nối${at ? `, số liệu dừng lúc ${at}` : ""}. Đang thử lại…` : at ? `Cập nhật ${at}` : "Đang tải…"
      }</span>`
    );
  }
  function setConnection(ok) {
    if (ok) lastOk = new Date();
    if (down === ok) announce(ok ? "Đã kết nối lại với máy chủ." : "Mất kết nối với máy chủ. Số liệu trên trang đã cũ.");
    down = !ok;
    paintConnection();
  }

  function live(url, every, render) {
    let busy = null;
    let again = false;
    const run = async () => {
      if (busy) {
        again = true;
        return busy;
      }
      busy = (async () => {
        let data;
        try {
          const res = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(8000) });
          if (!res.ok) throw new Error(String(res.status));
          data = await res.json();
        } catch (_) {
          setConnection(false);
          return;
        }
        setConnection(true);
        render(data); // lỗi vẽ phải hiện trong console, không được coi là mất mạng
      })().finally(() => {
        busy = null;
      });
      await busy;
      if (again) {
        again = false;
        return run();
      }
    };
    run();
    setInterval(() => document.hidden || run(), every);
    document.addEventListener("visibilitychange", () => document.hidden || run());
    return run;
  }

  function socket(path, onMessage) {
    const open = () => {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}${path}`);
      ws.onopen = () => onMessage({ type: "ws_reconnected", data: {} });
      ws.onmessage = (ev) => {
        let msg;
        try {
          msg = JSON.parse(ev.data);
        } catch (_) {
          return;
        }
        onMessage(msg);
      };
      ws.onclose = () => setTimeout(open, 2000);
    };
    open();
  }

  return {
    $, esc, morph, fillSelect, clock, time, num, pct,
    LEVEL, INCIDENT, levelOf, domain, trigger, className, plain,
    badge, statusBadge, note, empty, emptyRow,
    meter, gatewayMeters, gatewayCounters,
    LEGEND, graph, explanation, xaiMetrics,
    actions, post, confirmBox, announce, live, socket,
  };
})();
