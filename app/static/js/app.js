/* Smart Lab Entry Register - student form behaviour (no inline scripts: CSP safe). */
(function () {
  "use strict";

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function $(id) {
    return document.getElementById(id);
  }

  // --- autofill: HTMX fires the request, we rewrite the path and render JSON ---
  document.body.addEventListener("htmx:configRequest", function (e) {
    if (e.detail.elt && e.detail.elt.id === "register_number") {
      var rn = (e.detail.parameters.register_number || "").trim().toUpperCase();
      e.detail.path = "/api/students/" + encodeURIComponent(rn);
      delete e.detail.parameters.register_number;
    }
  });

  document.body.addEventListener("htmx:afterRequest", function (e) {
    if (!e.detail.elt || e.detail.elt.id !== "register_number") return;
    var info = $("student-info");
    var btn = $("submit-btn");
    if (!info) return;
    if (e.detail.successful) {
      try {
        var d = JSON.parse(e.detail.xhr.responseText);
        info.innerHTML =
          "<strong>" + esc(d.name) + "</strong>" +
          "<span>" + esc(d.department) + " &middot; Year " + esc(d.year) + "</span>";
        info.className = "student-info ok";
        if (btn) btn.disabled = false;
      } catch (err) { /* ignore */ }
    } else {
      var message = "Unknown register number";
      try { message = JSON.parse(e.detail.xhr.responseText).error.message; } catch (err) { /* ignore */ }
      info.textContent = message;
      info.className = "student-info error";
      if (e.detail.xhr.status === 404 && btn) btn.disabled = true;
    }
  });

  // --- live header + lab picker for laptops ---
  function refreshContext() {
    fetch("/api/context", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        var t = $("server-time");
        if (t) t.textContent = d.server_time;
        var lab = $("lab-name");
        if (lab) lab.textContent = d.lab_name || "Not set";
        var sys = $("system-number");
        if (sys) sys.textContent = d.is_laptop ? "Laptop" : (d.system_number || "Unknown");
        var picker = $("lab-picker");
        var select = $("lab_code");
        if (picker && select) {
          var needLab = d.is_laptop && !d.lab_code;
          picker.hidden = !needLab;
          if (select.options.length <= 1 && d.labs) {
            d.labs.forEach(function (l) {
              var o = document.createElement("option");
              o.value = l.code;
              o.textContent = l.name;
              select.appendChild(o);
            });
          }
        }
      })
      .catch(function () { /* offline is fine, server-rendered values remain */ });
  }

  if (document.getElementById("entry-form")) {
    refreshContext();
    setInterval(refreshContext, 30000);
  }

  // --- submit ---
  document.body.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (form.id !== "entry-form") return;
    ev.preventDefault();

    var errorBox = $("form-error");
    var confirmBox = $("confirmation");
    var btn = $("submit-btn");
    if (errorBox) { errorBox.hidden = true; errorBox.textContent = ""; }

    var payload = {
      register_number: ($("register_number").value || "").trim().toUpperCase(),
      in_time: $("in_time").value,
      out_time: $("out_time").value,
    };
    if (form.dataset.hasLab !== "true" && !document.getElementById("lab-picker").hidden) {
      payload.lab_code = $("lab_code") ? $("lab_code").value : null;
    }

    if (btn) btn.disabled = true;

    fetch("/api/entries", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) {
        return r.json().then(function (body) { return { status: r.status, body: body }; });
      })
      .then(function (res) {
        if (res.status === 201) {
          showConfirmation(res.body, confirmBox, form);
        } else {
          var msg = (res.body && res.body.error && res.body.error.message) || "Could not save your entry";
          if (errorBox) { errorBox.textContent = msg; errorBox.hidden = false; }
        }
      })
      .catch(function () {
        if (errorBox) { errorBox.textContent = "Network error, please tell the lab in-charge"; errorBox.hidden = false; }
      })
      .finally(function () {
        if (btn && (confirmBox ? confirmBox.hidden : true)) btn.disabled = false;
      });
  });

  function showConfirmation(entry, box, form) {
    if (!box) return;
    var rows = [
      ["Sno", entry.id],
      ["Name", entry.student_name],
      ["Register number", entry.register_number],
      ["Department", entry.department_name],
      ["Year", entry.student_year],
      ["Lab", entry.lab_name],
      ["System", entry.system_number],
      ["In time", fmt(entry.starts_at)],
      ["Out time", fmt(entry.ends_at)],
    ];
    box.innerHTML =
      '<h2>Entry saved</h2><dl>' +
      rows.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") +
      "</dl><p class=\"muted\">Thank you. Resetting for the next student&hellip;</p>";
    box.hidden = false;
    form.hidden = true;
    window.scrollTo({ top: 0, behavior: "smooth" });
    setTimeout(function () {
      box.hidden = true;
      form.hidden = false;
      form.reset();
      var info = $("student-info");
      if (info) { info.textContent = ""; info.className = "student-info"; }
      var btn = $("submit-btn");
      if (btn) btn.disabled = false;
      var rn = $("register_number");
      if (rn) rn.focus();
      refreshContext();
    }, 10000);
  }

  function fmt(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  }
})();
