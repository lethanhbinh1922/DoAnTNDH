/* Khung trang Cloud: thanh bên, thanh trạng thái và kênh sự kiện. Dùng UI từ /shared/ui.js */
const TN5 = (() => {
  const { esc, morph, $ } = UI;
  const NAV = [
    {
      id: "ops", title: "Vận hành",
      pages: [
        ["/fleet", "Giám sát 3 miền"],
        ["/incidents", "Sự cố"],
        ["/retrain", "Huấn luyện lại"],
      ],
    },
    {
      id: "ana", title: "Phân tích",
      pages: [
        ["/xai", "Giải thích XAI"],
        ["/privacy", "Riêng tư"],
        ["/fl", "Học liên kết"],
        ["/benchmark", "Đánh giá XAI"],
      ],
    },
  ];
  const listeners = new Set();
  let refresh = () => {};

  function mountShell(active) {
    const main = document.querySelector("main");
    main.id = "main";
    main.tabIndex = -1;
    const shell = document.createElement("div");
    shell.className = "shell";
    shell.innerHTML = `
      <header class="side">
        <div class="brand"><strong>TNver5</strong><span class="muted small">Phát hiện tấn công IoT đa miền</span></div>
        <nav aria-label="Các trang">
          ${NAV.map(
            (g) => `<div><p class="nav-title" id="nav-${g.id}">${g.title}</p><ul aria-labelledby="nav-${g.id}">${g.pages
              .map(([p, label]) => `<li><a href="${p}"${p === active ? ' aria-current="page"' : ""}>${label}</a></li>`)
              .join("")}</ul></div>`
          ).join("")}
        </nav>
        <div class="side-foot" id="side-foot"></div>
      </header>
      <div>
        <div class="top" role="region" aria-label="Trạng thái hệ thống">
          <div class="top-state" id="top-state"></div>
          <div class="conn" id="conn"><span class="muted">Đang tải…</span></div>
        </div>
      </div>`;
    const skip = document.createElement("a");
    skip.className = "skip";
    skip.href = "#main";
    skip.textContent = "Bỏ qua tới nội dung chính";
    document.body.prepend(skip, shell);
    shell.lastElementChild.append(main);
    refresh = UI.live("/api/dashboard/state", 3000, renderState);
    UI.socket("/ws/dashboard", (msg) => {
      if (msg.type === "overview") renderState(msg.data);
      else refresh();
      listeners.forEach((fn) => fn(msg));
    });
  }

  function renderState(ov) {
    if (!ov) return;
    const clients = ov.clients || [];
    morph(
      $("top-state"),
      `<span>Mô hình toàn cục <strong>v${ov.global_model_version}</strong> <span class="muted">(${(ov.global_class_names || []).length} lớp)</span></span>
       <span class="badges">${clients
         .map((c) => {
           const s = UI.LEVEL[UI.levelOf(c.status, c.telemetry)] || { tone: "", text: c.status };
           return UI.badge(s.tone, `${c.client_id}: ${s.text}`, true);
         })
         .join("")}</span>`
    );
    morph(
      $("side-foot"),
      `<div><span class="muted">Trang tại Edge</span><ul>${clients
        .map((c) => `<li><a href="http://${esc(location.hostname)}:${Number(c.ui_port)}" target="_blank" rel="noopener">${esc(c.client_id)}<span class="sr-only"> (mở thẻ mới)</span></a></li>`)
        .join("")}</ul></div>
       <p class="muted">Flower :${esc(ov.flower_port)} ${ov.flower_running ? "đang chạy" : "đã dừng"}<br>Cơ sở dữ liệu: ${esc(ov.db_backend === "postgresql" ? "PostgreSQL" : ov.db_backend)}</p>`
    );
  }

  return { mountShell, onMessage: (fn) => listeners.add(fn), refresh: () => refresh() };
})();
