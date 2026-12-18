/* Trang Edge: tài nguyên gateway, luật chặn, kết quả phân loại và giải thích XAI tại chỗ. */
(() => {
  const { $, esc, morph, badge, pct } = UI;
  let actionError = "";

  function renderAlert(st, t, level, rules) {
    let tone = "";
    let html = "";
    if (level === "ISOLATED") {
      tone = "bad";
      const hit = [];
      if (t.http_503_count) hit.push(`${t.http_503_count} phản hồi HTTP 503`);
      if (t.account_locked) hit.push("tài khoản bị khoá");
      if (t.telemetry_drop_pct > 0) hit.push(`rớt ${t.telemetry_drop_pct}% gói UDP`);
      html = `<p><strong>Gặp tấn công chưa biết, client đã bị cô lập.</strong>${hit.length ? ` Ảnh hưởng: ${esc(hit.join(", "))}.` : ""}</p>
        <p>Đồ thị ẩn danh đã gửi lên Cloud để phân tích. Client tạm ngừng học liên kết tới khi được khôi phục.</p>`;
    } else if (level === "UNDER_ATTACK") {
      tone = "bad";
      const ago = t.seconds_since_attack != null ? `, ${Math.round(t.seconds_since_attack)} giây trước` : "";
      const src = t.last_attack_source_masked ? ` từ <code>${esc(t.last_attack_source_masked)}</code>` : "";
      html = `<p><strong>Đang bị tấn công: ${esc(UI.className(t.last_attack_class))}</strong>${src}${ago}. Đã chặn ${t.mitigated_total || 0} lượt.</p>`;
    } else if (level === "DEFENDING") {
      tone = "warn";
      html = `<p><strong>Tấn công đã ngừng, đang giữ ${rules.length} luật chặn.</strong> Gỡ chặn khi muốn cho các nguồn này truy cập lại.</p>`;
    }
    const all = rules.length ? `<button class="btn" type="button" data-do="unblockAll">Gỡ mọi luật chặn (${rules.length})</button>` : "";
    morph(
      $("alert"),
      `<div class="stack">${html ? UI.note(tone, html, all) : ""}${actionError ? `<div role="alert">${UI.note("bad", `<strong>Chưa gỡ được luật chặn.</strong> ${esc(actionError)}`)}</div>` : ""}</div>`
    );
    $("alert").hidden = !html && !actionError;
    const s = UI.LEVEL[level];
    if (s) UI.announce(level === "HEALTHY" ? "" : `${st.display_name}: ${s.text}`);
  }

  function render(st) {
    const t = st.telemetry || {};
    const rules = t.active_mitigations || [];
    const level = UI.levelOf(st.status, t);
    document.title = `${UI.domain(st.domain)} (${st.client_id}) – TNver5`;
    $("title").textContent = `${UI.domain(st.domain)} (${st.client_id})`;
    $("sub").textContent = [
      `Gateway :${st.gateway_port}`,
      `mô hình v${st.model_version} (${(st.class_names || []).join(", ")})`,
      `${st.local_graph_count} đồ thị cục bộ`,
      `Flower ${st.flower_connected ? "đã kết nối" : "chưa kết nối"}`,
      st.scapy_sniffer_active ? "đang bắt gói L3/L4" : "",
    ]
      .filter(Boolean)
      .join(" · ");
    morph($("status"), UI.statusBadge(UI.LEVEL, level));
    renderAlert(st, t, level, rules);
    $("card-gw").dataset.tone = level === "ISOLATED" ? "bad" : "";
    morph($("gateway"), `<div>${UI.gatewayMeters(t)}</div>${UI.gatewayCounters(t)}`);

    const latest = st.latest_subgraph;
    const sub = latest && latest.subgraph;
    const sample = latest && latest.source_kind === "BENCHMARK";
    const threat = latest && !sample && (latest.is_ood || latest.predicted_class !== "Normal");
    morph($("xai-badge"), latest ? badge(threat ? "bad" : "info", `${UI.className(latest.predicted_class)} ${pct(Number(latest.confidence || 0) * 100)}`, threat) : "");
    const ex = st.explain_stats || {};
    $("xai-sub").textContent = sub ? `${UI.plain(sub.method)}, ${UI.clock(latest.timestamp)}. ${sample ? "Đây là mẫu trong tập đánh giá, không phải tấn công đang diễn ra. " : ""}Đã giải thích ${ex.explained ?? 0}, đang chờ ${ex.waiting ?? 0}, bỏ qua ${ex.dropped ?? 0} cảnh báo.` : "";
    morph(
      $("xai"),
      sub
        ? UI.graph(sub, "edge") + UI.LEGEND + UI.explanation(sub) + UI.xaiMetrics(sub)
        : UI.empty("Chưa có lời giải thích", "Lời giải thích đầu tiên sẽ hiện khi gateway phát hiện tấn công.")
    );

    $("btn-all").hidden = rules.length < 2 || level === "UNDER_ATTACK" || level === "DEFENDING";
    morph(
      $("rules"),
      rules.length
        ? rules
            .map(
              (m) => `<tr data-key="${esc(m.ip_masked)}|${esc(m.attack_class)}">
                <td class="mono">${esc(m.ip_masked)}</td><td>${esc(m.attack_class)}</td><td class="num">${m.blocked_count}</td><td class="num">${pct(m.confidence * 100)}</td>
                <td><button class="btn" data-size="sm" type="button" data-do="unblock" data-target="${esc(m.ip_masked)}">Gỡ<span class="sr-only"> chặn ${esc(m.ip_masked)}</span></button></td></tr>`
            )
            .join("")
        : UI.emptyRow(5, "Không có nguồn nào bị chặn")
    );

    const dets = (st.recent_detections || []).slice(0, 15);
    const hits = dets.filter((d) => d.predicted_class !== "Normal").length;
    $("det-sum").textContent = dets.length ? `${hits} cảnh báo trong ${dets.length} lần gần nhất` : "";
    morph(
      $("detections"),
      dets.length
        ? dets
            .map((d) => {
              const bad = d.predicted_class !== "Normal";
              return `<tr data-key="${esc(d.timestamp)}"><td>${UI.time(d.timestamp)}</td><td>${bad ? badge(d.is_ood ? "warn" : "bad", UI.className(d.predicted_class)) : '<span class="nowrap">Bình thường</span>'}</td><td class="num">${UI.num(d.behavior_dist, 2)}</td><td>${d.mitigated ? "Đã chặn" : "–"}</td></tr>`;
            })
            .join("")
        : UI.emptyRow(4, "Chưa có lưu lượng nào được phân tích")
    );
  }

  const load = UI.live("/api/state", 2000, render);
  async function unblock(target) {
    const r = await UI.post("/api/mitigation/unblock", { target });
    actionError = r.ok ? "" : r.error;
    if (r.ok) UI.announce("Đã gỡ luật chặn.");
    await load();
  }
  UI.actions({ unblock: (d) => unblock(d.target), unblockAll: () => unblock(null) });
  UI.socket("/ws", (msg) => (msg.type === "state" ? render(msg.data) : load()));
})();
