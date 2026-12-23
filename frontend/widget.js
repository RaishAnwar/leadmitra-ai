/* LeadMitra AI embed widget.
   Usage on any website:
     <script src="https://YOUR-LEADMITRA-HOST/widget.js" data-business="glowcare-dental"></script>
   The API host is taken from this script's own URL, so the snippet works
   wherever LeadMitra is deployed. Everything renders inside a shadow
   DOM, so host-site CSS cannot break the widget and vice versa. */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script) return;
  var slug = script.getAttribute("data-business") || "glowcare-dental";
  var origin = new URL(script.src).origin;
  var context = {};
  var business = null;
  var leadOpen = false;
  var lastIntent = "";

  var host = document.createElement("div");
  host.id = "leadmitra-widget";
  document.body.appendChild(host);
  var root = host.attachShadow({ mode: "open" });

  root.innerHTML =
    "<style>" +
    ":host{all:initial}" +
    "*{box-sizing:border-box;font-family:system-ui,-apple-system,'Segoe UI',sans-serif}" +
    ".btn{position:fixed;right:18px;bottom:18px;z-index:2147483000;background:#0e6e63;color:#fff;" +
    "border:0;border-radius:999px;padding:13px 20px;font-size:15px;font-weight:700;cursor:pointer;" +
    "box-shadow:0 10px 28px rgba(0,0,0,.25)}" +
    ".btn:focus-visible,.send:focus-visible{outline:3px solid #e3a93c;outline-offset:2px}" +
    ".panel{position:fixed;right:18px;bottom:76px;z-index:2147483000;width:min(370px,calc(100vw - 24px));" +
    "height:min(540px,calc(100vh - 100px));background:#fff;border-radius:18px;overflow:hidden;" +
    "box-shadow:0 24px 60px rgba(0,0,0,.3);display:none;flex-direction:column}" +
    ".panel.open{display:flex}" +
    ".head{background:#083f39;color:#fff;padding:14px 16px;display:flex;justify-content:space-between;align-items:center}" +
    ".head b{display:block;font-size:15px}.head small{opacity:.85;font-size:12px}" +
    ".close{background:none;border:0;color:#fff;font-size:20px;cursor:pointer;line-height:1}" +
    ".msgs{flex:1;overflow-y:auto;padding:14px;background:#fbf8f1;display:flex;flex-direction:column;gap:9px}" +
    ".msg{max-width:85%;padding:9px 12px;border-radius:14px;font-size:14px;line-height:1.5;word-wrap:break-word}" +
    ".bot{background:#e9f2ef;align-self:flex-start;border-bottom-left-radius:4px}" +
    ".me{background:#0e6e63;color:#fff;align-self:flex-end;border-bottom-right-radius:4px}" +
    ".chips{display:flex;gap:6px;flex-wrap:wrap;padding:0 14px 10px;background:#fbf8f1}" +
    ".chip{border:1.5px solid #0e6e63;color:#0e6e63;background:#fff;border-radius:999px;" +
    "padding:5px 11px;font-size:12.5px;font-weight:600;cursor:pointer}" +
    ".form{display:flex;gap:7px;padding:11px;border-top:1px solid #e2dac8;background:#fff}" +
    ".form input{flex:1;min-width:0;border:1.5px solid #e2dac8;border-radius:999px;padding:10px 14px;font-size:14px}" +
    ".send{background:#0e6e63;color:#fff;border:0;border-radius:999px;padding:10px 16px;font-weight:700;cursor:pointer}" +
    ".lead{display:none;gap:7px;padding:11px;border-top:1px solid #e2dac8;background:#fff8ea}" +
    ".lead.show{display:grid;grid-template-columns:1fr 1fr}" +
    ".lead input,.lead select{border:1.5px solid #e2dac8;border-radius:9px;padding:9px 11px;font-size:14px;width:100%;min-width:0;background:#fff}" +
    ".lead button{grid-column:1/-1;background:#e3a93c;color:#0b211f;border:0;border-radius:999px;" +
    "padding:11px;font-weight:700;cursor:pointer;font-size:14px}" +
    ".credit{font-size:10.5px;color:#5d706c;text-align:center;padding:6px;background:#fff}" +
    "</style>" +
    '<button class="btn" aria-haspopup="dialog" aria-expanded="false">Chat with us</button>' +
    '<div class="panel" role="dialog" aria-label="Chat">' +
    '  <div class="head"><div><b class="bname">Loading…</b><small class="bmeta">Replies instantly</small></div>' +
    '  <button class="close" aria-label="Close chat">&times;</button></div>' +
    '  <div class="msgs" aria-live="polite"></div><div class="chips"></div>' +
    '  <form class="lead"><input name="name" placeholder="Your name" maxlength="80" required>' +
    '  <input name="phone" placeholder="Phone number with country code" inputmode="tel" maxlength="25" required>' +
    '  <select name="service" aria-label="Service"></select>' +
    '  <input name="message" placeholder="Any message (optional)" maxlength="300">' +
    '  <button type="submit">Request a callback</button></form>' +
    '  <form class="form"><input name="text" placeholder="Ask about services, prices, timings…" maxlength="500" autocomplete="off" aria-label="Your message">' +
    '  <button class="send" type="submit">Send</button></form>' +
    '  <div class="credit">Powered by LeadMitra AI · Your number is used only for the callback you request.</div></div>';

  var $ = function (s) { return root.querySelector(s); };
  var panel = $(".panel"), msgs = $(".msgs"), chipsBox = $(".chips"), leadForm = $(".lead");

  function addMsg(text, who) {
    var d = document.createElement("div");
    d.className = "msg " + who;
    d.textContent = text;
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
  }
  function showChips(list) {
    chipsBox.innerHTML = "";
    (list || []).slice(0, 3).forEach(function (c) {
      var b = document.createElement("button");
      b.className = "chip"; b.type = "button"; b.textContent = c;
      b.onclick = function () { send(c); };
      chipsBox.appendChild(b);
    });
  }
  function openLead(service) {
    leadOpen = true;
    leadForm.classList.add("show");
    // Always sync to latest intent; no service clears stale selection.
    var sel = leadForm.service;
    sel.value = "General Enquiry";
    if (service) {
      for (var i = 0; i < sel.options.length; i++) {
        if (sel.options[i].value === service) { sel.selectedIndex = i; break; }
      }
    }
  }

  function send(text) {
    addMsg(text, "me");
    showChips([]);
    fetch(origin + "/api/businesses/" + encodeURIComponent(slug) + "/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, context: context })
    }).then(function (r) {
      if (!r.ok) throw new Error("chat failed");
      return r.json();
    }).then(function (out) {
      context = out.context || {};
      lastIntent = out.intent || "";
      addMsg(out.reply, "bot");
      showChips(out.suggestions);
      if (out.ask_lead) openLead(out.service);
    }).catch(function () {
      addMsg("Sorry, I could not connect just now. Please try again in a minute, " +
             "or leave your number below and we will call you.", "bot");
      openLead(context.last_service);
    });
  }

  $(".btn").onclick = function () {
    var open = panel.classList.toggle("open");
    this.setAttribute("aria-expanded", open ? "true" : "false");
    if (open && !msgs.children.length) {
      addMsg(business
        ? "Hello! Welcome to " + business.name + ". Ask me about services, prices or hours."
        : "Hello! Ask me about services, prices or hours.", "bot");
      showChips(["What are your prices?", "What are your timings?", "I want to book"]);
    }
  };
  $(".close").onclick = function () { panel.classList.remove("open"); };
  $(".form").onsubmit = function (e) {
    e.preventDefault();
    var input = this.text;
    if (!input.value.trim()) return;
    send(input.value.trim());
    input.value = "";
  };
  leadForm.service.onchange = function () { lastIntent = ""; };
  leadForm.onsubmit = function (e) {
    e.preventDefault();
    var lead = {
      name: leadForm.name.value.trim(),
      phone: leadForm.phone.value.replace(/\D/g, "").replace(/^00(?=\d{9,})/, ""),
      service: leadForm.service.value,
      intent: lastIntent,
      message: leadForm.message.value.trim(),
      source: "embed-widget"
    };
    if (lead.name.length < 2) return addMsg("Please enter your name.", "bot");
    if (!/^\d{7,15}$/.test(lead.phone)) return addMsg("Please enter a valid phone number with country code, e.g. +1 512 555 0101.", "bot");
    fetch(origin + "/api/businesses/" + encodeURIComponent(slug) + "/leads", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(lead)
    }).then(function (r) {
      if (!r.ok) throw new Error("lead failed");
      return r.json();
    }).then(function () {
      leadForm.classList.remove("show");
      leadForm.reset();
      addMsg("Thank you, " + lead.name.split(" ")[0] + "! Your " + lead.service +
             " callback request is saved. This is not a confirmed booking. Our team will call " + lead.phone + " to confirm.", "bot");
    }).catch(function () {
      addMsg("That did not save — please check your connection and try once more.", "bot");
    });
  };

  fetch(origin + "/api/businesses/" + encodeURIComponent(slug))
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (biz) {
      if (!biz) return;
      business = biz;
      $(".bname").textContent = biz.name;
      $(".bmeta").textContent = biz.location + " · " + biz.timing;
      leadForm.service.innerHTML = biz.services.map(function (s) {
        return '<option value="' + s.name.replace(/"/g, "&quot;") + '">' +
               s.name.replace(/</g, "&lt;") + "</option>";
      }).join("") + '<option value="General Enquiry">General Enquiry</option>';
    })
    .catch(function () { $(".bname").textContent = "Chat with us"; });
})();
