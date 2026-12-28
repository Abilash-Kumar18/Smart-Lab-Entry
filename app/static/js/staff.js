/* Staff area behaviour. Loaded only on staff/admin pages (CSP safe). */
(function () {
  "use strict";

  function $(id) { return document.getElementById(id); }

  function csrfToken() {
    var holder = document.querySelector("[data-csrf]");
    var value = holder ? holder.getAttribute("data-csrf") : "";
    if (value) return value;
    var match = document.cookie.match(/(?:^|; )lr_csrf=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  async function api(url, options) {
    options = options || {};
    options.headers = Object.assign(
      { Accept: "application/json", "X-CSRF-Token": csrfToken() },
      options.headers || {}
    );
    var res = await fetch(url, options);
    var body = null;
    if (res.status !== 204) {
      body = await res.json().catch(function () { return null; });
    }
    if (!res.ok) {
      var msg = (body && body.error && body.error.message) || ("Request failed (" + res.status + ")");
      throw new Error(msg);
    }
    return body;
  }

  function el(tag, text) {
    var node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function fmt(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleString([], { hour12: false });
  }

  function renderImportResult(box, res) {
    box.innerHTML = "";
    var rejected = res.rejected_rows || [];
    if (!rejected.length) {
      box.textContent = "All rows imported.";
      return;
    }
    box.appendChild(el("strong", "Rejected rows:"));
    var list = el("ul");
    rejected.forEach(function (x) {
      list.appendChild(el("li", "line " + x.line + ": " + x.reason));
    });
    box.appendChild(list);
  }

  // ---- logout ----
  var logout = $("logout-btn");
  if (logout) {
    logout.addEventListener("click", function () {
      api("/staff/logout", { method: "POST" })
        .then(function () { window.location = "/staff/login"; })
        .catch(function () { window.location = "/staff/login"; });
    });
  }

  // ---- entries page ----
  var entriesTable = $("entries-table");
  if (entriesTable) {
    var canEdit = entriesTable.dataset.canEdit === "true";
    var state = { page: 1, pageSize: 25, total: 0 };

    function entryQuery(includePaging) {
      var form = $("filters");
      var params = new URLSearchParams();
      new FormData(form).forEach(function (v, k) { if (v) params.set(k, v); });
      if (includePaging) {
        params.set("page", state.page);
        params.set("page_size", state.pageSize);
      }
      return params;
    }

    function load() {
      var exportParams = entryQuery(false);
      $("export-link").href = "/api/staff/entries/export.csv?" + exportParams.toString();
      api("/api/staff/entries?" + entryQuery(true).toString())
        .then(render)
        .catch(function (e) { renderError(e.message); });
    }

    function render(data) {
      state.total = data.total;
      var tbody = entriesTable.tBodies[0];
      tbody.innerHTML = "";
      if (!data.items.length) {
        var tr = document.createElement("tr");
        var td = el("td", "No entries for these filters.");
        td.colSpan = 12; td.className = "muted";
        tr.appendChild(td); tbody.appendChild(tr);
      }
      data.items.forEach(function (e) {
        var tr = document.createElement("tr");
        [e.id, e.register_number, e.student_name, e.department_name, e.student_year,
         e.lab_name, e.system_number, e.slot_label || "Custom",
         fmt(e.starts_at), fmt(e.ends_at)].forEach(function (v) {
          tr.appendChild(el("td", v == null ? "" : String(v)));
        });
        var statusTd = el("td");
        var badge = el("span", e.status);
        badge.className = "badge " + e.status;
        statusTd.appendChild(badge);
        tr.appendChild(statusTd);

        var actions = el("td");
        if (canEdit && e.status === "active") {
          var edit = el("button", "Edit");
          edit.type = "button"; edit.className = "small secondary";
          edit.addEventListener("click", function () { editEntry(e); });
          var cancel = el("button", "Cancel");
          cancel.type = "button"; cancel.className = "small danger";
          cancel.addEventListener("click", function () { cancelEntry(e); });
          actions.appendChild(edit);
          actions.appendChild(document.createTextNode(" "));
          actions.appendChild(cancel);
        }
        tr.appendChild(actions);
        tbody.appendChild(tr);
      });
      $("page-info").textContent = "Page " + data.page + " \u00b7 " + data.total + " entries";
    }

    function renderError(msg) {
      var tbody = entriesTable.tBodies[0];
      tbody.innerHTML = "";
      var tr = document.createElement("tr");
      var td = el("td", msg);
      td.colSpan = 12; td.className = "error";
      tr.appendChild(td); tbody.appendChild(tr);
    }

    function editEntry(e) {
      var pc = prompt("New PC number (blank to keep " + e.system_number + "):", "");
      if (pc === null) return;
      var inTime = prompt("New in time (HH:MM), blank to keep:", "");
      if (inTime === null) return;
      var outTime = prompt("New out time (HH:MM), blank to keep:", "");
      if (outTime === null) return;
      var reason = prompt("Reason for change (required, min 3 chars):", "");
      if (!reason) return;
      var body = { reason: reason };
      if (pc.trim()) body.system_number = pc.trim();
      if (inTime.trim()) body.in_time = inTime.trim();
      if (outTime.trim()) body.out_time = outTime.trim();
      api("/api/staff/entries/" + e.id, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }).then(load).catch(function (err) { alert(err.message); });
    }

    function cancelEntry(e) {
      var reason = prompt("Reason for cancelling (required, min 3 chars):", "");
      if (!reason) return;
      api("/api/staff/entries/" + e.id + "/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason }),
      }).then(load).catch(function (err) { alert(err.message); });
    }

    $("filters").addEventListener("submit", function (ev) { ev.preventDefault(); state.page = 1; load(); });
    $("prev-page").addEventListener("click", function () { if (state.page > 1) { state.page--; load(); } });
    $("next-page").addEventListener("click", function () {
      if (state.page * state.pageSize < state.total) { state.page++; load(); }
    });
    load();
  }

  // ---- live page ----
  var liveBody = $("live-body");
  if (liveBody) {
    var loadLive = function () {
      api("/api/staff/live").then(function (data) {
        $("live-updated").textContent = "Updated " + fmt(data.generated_at);
        liveBody.innerHTML = "";
        if (!data.labs.length) { liveBody.appendChild(el("p", "Nobody is in a lab right now.")); return; }
        data.labs.forEach(function (lab) {
          var panel = el("div"); panel.className = "panel";
          panel.appendChild(el("h3", lab.lab_name + " (" + lab.entries.length + ")"));
          var table = el("table");
          var thead = el("thead"); var hr = el("tr");
          ["Register no.", "Name", "PC no.", "Slot", "In", "Out"].forEach(function (h) { hr.appendChild(el("th", h)); });
          thead.appendChild(hr); table.appendChild(thead);
          var tbody = el("tbody");
          lab.entries.forEach(function (e) {
            var tr = el("tr");
            [e.register_number, e.student_name, e.system_number, e.slot_label || "Custom",
             fmt(e.starts_at), fmt(e.ends_at)]
              .forEach(function (v) { tr.appendChild(el("td", v == null ? "" : String(v))); });
            tbody.appendChild(tr);
          });
          table.appendChild(tbody); panel.appendChild(table); liveBody.appendChild(panel);
        });
      }).catch(function (e) { liveBody.textContent = e.message; });
    };
    loadLive();
    setInterval(loadLive, 30000);
  }

  // ---- conflicts page ----
  var conflictsBody = $("conflicts-body");
  if (conflictsBody) {
    api("/api/staff/conflicts").then(function (data) {
      conflictsBody.innerHTML = "";
      if (!data.items.length) { conflictsBody.appendChild(el("p", "No conflicts found.")); return; }
      var table = el("table"); var thead = el("thead"); var hr = el("tr");
      ["Lab", "PC no.", "Student A", "Student B", "A slot", "B slot"].forEach(function (h) {
        hr.appendChild(el("th", h));
      });
      thead.appendChild(hr); table.appendChild(thead);
      var tbody = el("tbody");
      data.items.forEach(function (c) {
        var tr = el("tr");
        [c.lab_name, c.system_number, c.a_reg + " " + c.a_name, c.b_reg + " " + c.b_name,
         fmt(c.a_start) + " - " + fmt(c.a_end), fmt(c.b_start) + " - " + fmt(c.b_end)]
          .forEach(function (v) { tr.appendChild(el("td", String(v))); });
        tbody.appendChild(tr);
      });
      table.appendChild(tbody); conflictsBody.appendChild(table);
    }).catch(function (e) { conflictsBody.textContent = e.message; });
  }

  // ---- summary page ----
  var summaryTable = $("summary-table");
  if (summaryTable) {
    var lastRows = [];
    function loadSummary() {
      var params = new URLSearchParams();
      params.set("dimension", $("s-dim").value);
      if ($("s-from").value) params.set("from", $("s-from").value);
      if ($("s-to").value) params.set("to", $("s-to").value);
      api("/api/staff/reports/summary?" + params.toString()).then(function (data) {
        lastRows = data.rows;
        var tbody = summaryTable.tBodies[0]; tbody.innerHTML = "";
        if (!data.rows.length) {
          var tr = el("tr"); var td = el("td", "No data."); td.colSpan = 3; td.className = "muted";
          tr.appendChild(td); tbody.appendChild(tr); return;
        }
        data.rows.forEach(function (r) {
          var tr = el("tr");
          [r.label != null ? r.label : r.key, r.count, r.hours]
            .forEach(function (v) { tr.appendChild(el("td", String(v))); });
          tbody.appendChild(tr);
        });
      }).catch(function (e) {
        var tbody = summaryTable.tBodies[0]; tbody.innerHTML = "";
        var tr = el("tr"); var td = el("td", e.message); td.colSpan = 3; td.className = "error";
        tr.appendChild(td); tbody.appendChild(tr);
      });
    }
    $("summary-filters").addEventListener("submit", function (ev) { ev.preventDefault(); loadSummary(); });
    $("summary-csv").addEventListener("click", function () {
      var lines = ["group,entries,hours"];
      lastRows.forEach(function (r) {
        var label = String(r.label != null ? r.label : r.key).replace(/"/g, '""');
        lines.push('"' + label + '",' + r.count + "," + r.hours);
      });
      var blob = new Blob([lines.join("\n")], { type: "text/csv" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a"); a.href = url; a.download = "summary.csv"; a.click();
      URL.revokeObjectURL(url);
    });
    loadSummary();
  }

  // ---- admin page ----
  if ($("admin-flash")) {
    var flash = function (msg, ok) {
      var box = $("admin-flash");
      box.textContent = msg;
      box.className = "flash " + (ok ? "ok" : "err");
      box.hidden = false;
    };

    $("import-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var fd = new FormData();
      fd.append("file", $("import-file").files[0]);
      api("/api/admin/students/import", { method: "POST", body: fd })
        .then(function (r) {
          flash("Students: added " + r.rows_added + ", updated " + r.rows_updated + ", rejected " + r.rows_rejected, true);
          renderImportResult($("import-result"), r);
        })
        .catch(function (e) { flash(e.message, false); });
    });

    $("system-import-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var fd = new FormData();
      fd.append("file", $("system-import-file").files[0]);
      api("/api/admin/systems/import", { method: "POST", body: fd })
        .then(function (r) {
          flash("PCs: added " + r.rows_added + ", updated " + r.rows_updated + ", rejected " + r.rows_rejected, true);
          renderImportResult($("system-import-result"), r);
          loadSystems();
        })
        .catch(function (e) { flash(e.message, false); });
    });

    $("student-search").addEventListener("submit", function (ev) {
      ev.preventDefault();
      api("/api/admin/students?q=" + encodeURIComponent($("student-q").value))
        .then(function (data) {
          var box = $("student-results"); box.innerHTML = "";
          if (!data.items.length) { box.textContent = "No students found."; return; }
          var table = el("table"); var tbody = el("tbody");
          data.items.forEach(function (s) {
            var tr = el("tr");
            [s.register_number, s.name, s.department, s.year, s.active ? "active" : "inactive"]
              .forEach(function (v) { tr.appendChild(el("td", String(v))); });
            tbody.appendChild(tr);
          });
          table.appendChild(tbody); box.appendChild(table);
        })
        .catch(function (e) { flash(e.message, false); });
    });

    $("lab-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      api("/api/admin/labs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: $("lab-code").value, name: $("lab-name").value,
          department_code: $("lab-dept").value || null,
          opens_at: $("lab-opens").value, closes_at: $("lab-closes").value,
        }),
      }).then(function () { flash("Lab added", true); loadLabs(); ev.target.reset(); })
        .catch(function (e) { flash(e.message, false); });
    });

    function loadLabs() {
      api("/api/admin/labs").then(function (data) {
        var box = $("lab-list"); box.innerHTML = "";
        var table = el("table"); var tbody = el("tbody");
        data.items.forEach(function (l) {
          var tr = el("tr");
          [l.id, l.code, l.name, l.opens_at + "-" + l.closes_at, l.active ? "active" : "inactive"]
            .forEach(function (v) { tr.appendChild(el("td", String(v))); });
          tbody.appendChild(tr);
        });
        table.appendChild(tbody); box.appendChild(table);
      });
    }

    $("system-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      api("/api/admin/systems", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lab_id: parseInt($("system-lab").value, 10),
          system_number: $("system-number").value.trim(),
        }),
      }).then(function () { flash("PC added", true); loadSystems(); ev.target.reset(); })
        .catch(function (e) { flash(e.message, false); });
    });

    function loadSystems() {
      api("/api/admin/systems").then(function (data) {
        var box = $("system-list"); box.innerHTML = "";
        if (!data.items.length) { box.textContent = "No PCs registered yet."; return; }
        var table = el("table"); var tbody = el("tbody");
        data.items.forEach(function (s) {
          var tr = el("tr");
          [s.system_number, s.lab_name || ("lab " + s.lab_id), s.active ? "active" : "inactive"]
            .forEach(function (v) { tr.appendChild(el("td", String(v))); });
          tbody.appendChild(tr);
        });
        table.appendChild(tbody); box.appendChild(table);
      });
    }

    $("staff-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var labIds = $("staff-labs").value.split(",").map(function (x) { return parseInt(x.trim(), 10); })
        .filter(function (x) { return !isNaN(x); });
      api("/api/admin/staff", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: $("staff-username").value, name: $("staff-name").value,
          password: $("staff-password").value, role: $("staff-role").value,
          department_code: $("staff-dept").value || null, lab_ids: labIds,
        }),
      }).then(function () { flash("Staff added", true); loadStaff(); ev.target.reset(); })
        .catch(function (e) { flash(e.message, false); });
    });

    function loadStaff() {
      api("/api/admin/staff").then(function (data) {
        var box = $("staff-list"); box.innerHTML = "";
        var table = el("table"); var tbody = el("tbody");
        data.items.forEach(function (s) {
          var tr = el("tr");
          [s.id, s.username, s.name, s.role, "labs: " + (s.lab_ids || []).join(","), s.active ? "active" : "inactive"]
            .forEach(function (v) { tr.appendChild(el("td", String(v))); });
          tbody.appendChild(tr);
        });
        table.appendChild(tbody); box.appendChild(table);
      });
    }

    function loadAudit() {
      api("/api/admin/audit-log").then(function (data) {
        var box = $("audit-list"); box.innerHTML = "";
        var table = el("table"); var thead = el("thead"); var hr = el("tr");
        ["When", "Staff", "Entry", "Action", "Reason"].forEach(function (h) { hr.appendChild(el("th", h)); });
        thead.appendChild(hr); table.appendChild(thead);
        var tbody = el("tbody");
        data.items.forEach(function (a) {
          var tr = el("tr");
          [fmt(a.created_at), a.staff_id, a.entry_id, a.action, a.reason || ""]
            .forEach(function (v) { tr.appendChild(el("td", v == null ? "" : String(v))); });
          tbody.appendChild(tr);
        });
        table.appendChild(tbody); box.appendChild(table);
      }).catch(function (e) { $("audit-list").textContent = e.message; });
    }

    loadLabs(); loadSystems(); loadStaff(); loadAudit();
  }
})();
