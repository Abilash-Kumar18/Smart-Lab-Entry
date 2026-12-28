/* Smart Lab Entry Register - student form behaviour (CSP safe, no inline scripts). */
(function () {
  "use strict";

  var slotTouched = false;
  var studentValid = true;
  var pcValid = true;
  var pcTimer = null;

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function $(id) { return document.getElementById(id); }

  function updateSubmitState() {
    var btn = $("submit-btn");
    if (!btn) return;
    btn.disabled = !(studentValid && pcValid);
  }

  function syncSlotHighlight() {
    var boxes = document.querySelectorAll('#slot-list input[type="checkbox"]');
    boxes.forEach(function (box) {
      var label = box.closest(".slot-option");
      if (label) label.classList.toggle("checked", box.checked);
    });
  }

  // --- Register number autofill (HTMX) ---
  document.body.addEventListener("htmx:configRequest", function (e) {
    if (e.detail.elt && e.detail.elt.id === "register_number") {
      var rn = (e.detail.parameters.register_number || "").trim().toUpperCase();
      if (!rn) {
        e.preventDefault();
        var info = $("student-info");
        if (info) { info.textContent = ""; info.className = "student-info"; }
        studentValid = true;
        updateSubmitState();
        return;
      }
      e.detail.path = "/api/students/" + encodeURIComponent(rn);
      delete e.detail.parameters.register_number;
    }
  });

  document.body.addEventListener("htmx:afterRequest", function (e) {
    if (!e.detail.elt || e.detail.elt.id !== "register_number") return;
    var info = $("student-info");
    if (!info) return;
    if (e.detail.successful) {
      try {
        var d = JSON.parse(e.detail.xhr.responseText);
        info.innerHTML =
          "<strong>" + esc(d.name) + "</strong>" +
          "<span>" + esc(d.department) + " &middot; Year " + esc(d.year) + "</span>";
        info.className = "student-info ok";
        studentValid = true;
      } catch (err) { /* ignore */ }
    } else {
      var message = "Unknown register number";
      try { message = JSON.parse(e.detail.xhr.responseText).error.message; } catch (err) { /* ignore */ }
      info.textContent = message;
      info.className = "student-info error";
      studentValid = e.detail.xhr.status !== 404;
    }
    updateSubmitState();
  });

  // --- Numeric PC number validation preview ---
  var pcInput = $("system_number");
  if (pcInput) {
    pcInput.addEventListener("input", function () {
      var val = pcInput.value.replace(/[^0-9]/g, "");
      if (pcInput.value !== val) pcInput.value = val;
      var info = $("system-info");
      clearTimeout(pcTimer);
      if (!val) {
        if (info) { info.textContent = ""; info.className = "student-info"; }
        pcValid = true;
        updateSubmitState();
        return;
      }
      pcTimer = setTimeout(function () {
        fetch("/api/systems/" + encodeURIComponent(val), { headers: { Accept: "application/json" } })
          .then(function (r) {
            return r.json().then(function (body) { return { ok: r.ok, body: body }; });
          })
          .then(function (res) {
            if (!info) return;
            if (res.ok) {
              info.innerHTML =
                "<strong>PC " + esc(res.body.system_number) + "</strong>" +
                "<span>" + esc(res.body.lab_name) + "</span>";
              info.className = "student-info ok";
              pcValid = true;
            } else {
              var msg = (res.body && res.body.error && res.body.error.message) || "PC number not found";
              info.textContent = msg;
              info.className = "student-info error";
              pcValid = false;
            }
            updateSubmitState();
          })
          .catch(function () {
            pcValid = true;
            updateSubmitState();
          });
      }, 300);
    });
  }

  // --- Slot checkbox UX ---
  var slotList = $("slot-list");
  if (slotList) {
    slotList.addEventListener("change", function () {
      slotTouched = true;
      syncSlotHighlight();
    });
    syncSlotHighlight();
  }

  function applyDefaults(defaults) {
    var boxes = document.querySelectorAll('#slot-list input[type="checkbox"]');
    boxes.forEach(function (box) {
      box.checked = defaults.indexOf(box.value) !== -1;
    });
    syncSlotHighlight();
    var hint = $("slot-hint");
    if (hint) {
      hint.textContent = defaults.length
        ? "Pre-selected for the current session. Adjust if needed."
        : "Lunch break window \u2014 please tick the slot(s) you are using.";
    }
  }

  function refreshContext(forceDefaults) {
    fetch("/api/context", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        var t = $("server-time");
        if (t) t.textContent = d.server_time;
        var dt = $("server-date");
        if (dt) dt.textContent = d.server_date;
        var closeText = $("closes-at-text");
        if (closeText) closeText.textContent = d.closes_at;

        var banner = $("closed-banner");
        var form = $("entry-form");
        var confirmBox = $("confirmation");
        var confirmHidden = confirmBox ? confirmBox.hidden : true;
        if (!d.accepting_entries) {
          if (banner) banner.hidden = false;
          if (form && confirmHidden) form.hidden = true;
        } else {
          if (banner) banner.hidden = true;
          if (form && confirmHidden) form.hidden = false;
        }

        if ((forceDefaults || !slotTouched) && d.default_slots && d.accepting_entries) {
          applyDefaults(d.default_slots);
        }
      })
      .catch(function () { /* keep server-rendered values */ });
  }

  if ($("entry-form")) {
    setInterval(function () { refreshContext(false); }, 30000);
  }

  // --- Submit ---
  document.body.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (form.id !== "entry-form") return;
    ev.preventDefault();

    var errorBox = $("form-error");
    var confirmBox = $("confirmation");
    var btn = $("submit-btn");
    if (errorBox) { errorBox.hidden = true; errorBox.textContent = ""; }

    var checked = Array.prototype.slice.call(
      document.querySelectorAll('#slot-list input[type="checkbox"]:checked')
    ).map(function (b) { return b.value; });

    if (!checked.length) {
      if (errorBox) {
        errorBox.textContent = "Please select at least one time slot";
        errorBox.hidden = false;
      }
      return;
    }

    var payload = {
      register_number: ($("register_number").value || "").trim().toUpperCase(),
      system_number: ($("system_number").value || "").trim(),
      slots: checked,
    };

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
          showConfirmation(res.body.entries || [], confirmBox, form);
        } else {
          var msg = (res.body && res.body.error && res.body.error.message) || "Could not save your entry";
          if (errorBox) { errorBox.textContent = msg; errorBox.hidden = false; }
        }
      })
      .catch(function () {
        if (errorBox) {
          errorBox.textContent = "Network error, please tell the lab in-charge";
          errorBox.hidden = false;
        }
      })
      .finally(function () {
        if (btn && (confirmBox ? confirmBox.hidden : true)) updateSubmitState();
      });
  });

  function showConfirmation(entries, box, form) {
    if (!box || !entries.length) return;
    var first = entries[0];
    var slotLines = entries.map(function (e) {
      return (e.slot_label || (fmt(e.starts_at) + " - " + fmt(e.ends_at))) + " (Sno " + e.id + ")";
    }).join(", ");

    var rows = [
      ["Name", first.student_name],
      ["Register number", first.register_number],
      ["Department", first.department_name],
      ["Year", first.student_year],
      ["Lab", first.lab_name],
      ["PC number", first.system_number],
      ["Slots saved", slotLines],
    ];
    box.innerHTML =
      "<h2>Entry saved</h2><dl>" +
      rows.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") +
      '</dl><p class="muted">Thank you. Resetting for the next student&hellip;</p>';
    box.hidden = false;
    form.hidden = true;
    window.scrollTo({ top: 0, behavior: "smooth" });
    setTimeout(function () {
      box.hidden = true;
      form.reset();
      slotTouched = false;
      studentValid = true;
      pcValid = true;
      var sInfo = $("student-info");
      if (sInfo) { sInfo.textContent = ""; sInfo.className = "student-info"; }
      var pInfo = $("system-info");
      if (pInfo) { pInfo.textContent = ""; pInfo.className = "student-info"; }
      updateSubmitState();
      refreshContext(true);
      var rn = $("register_number");
      if (rn && !form.hidden) rn.focus();
    }, 10000);
  }

  function fmt(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  }
})();
