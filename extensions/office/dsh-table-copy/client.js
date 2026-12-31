// MIT dsh-table-copy 0.1.0, workplace build. On-demand plain text only.
window.__ModuleLoader__.load({
  id: "dsh-table-copy",
  factory: () => {
    var module = { exports: {} };
    var exports = module.exports;

    var CAPTION_CLASS = "dtc-tools";
    var GROUP_CLASS = "dtc-tools-group";
    var BTN_CLASS = "dtc-btn";
    var STYLE_ATTR = "data-dtc-style";
    var DONE_ATTR = "data-dtc-tools";
    var TOAST_CLASS = "dtc-toast";
    var TABLE_HOST = '[class*="tableScroll"], [class*="_markdown_"]';

    var TEXT = {
      zh: {
        toolbar: "表格操作",
        markdown: "复制 Markdown",
        sheet: "复制到表格（文本）",
        copied: "已复制",
        failed: "复制失败",
      },
      en: {
        toolbar: "Table actions",
        markdown: "Copy Markdown",
        sheet: "Copy for spreadsheet (text)",
        copied: "Copied",
        failed: "Copy failed",
      }
    };

    function detectLang() {
      var lang = (document.documentElement.lang || window.navigator.language || "").toLowerCase();
      return lang.indexOf("zh") === 0 ? "zh" : "en";
    }

    var LANG = detectLang();

    function t(key) {
      var table = TEXT[LANG] || TEXT.en;
      return table[key] || TEXT.en[key] || key;
    }

    var ICON_SHEET =
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<rect x="2" y="3" width="12" height="10" rx="2"></rect>' +
      '<circle cx="5.6" cy="6.4" r="1.05"></circle>' +
      '<path d="M3.4 11.5l2.9-2.9a1 1 0 0 1 1.4 0l2.2 2.2 1.1-1.1a1 1 0 0 1 1.4 0l.8.8"></path>' +
      "</svg>";

    var ICON_COPY =
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<rect x="5.6" y="5.6" width="7.9" height="7.9" rx="1.8"></rect>' +
      '<path d="M10.4 3.7A1.7 1.7 0 0 0 8.8 2H4.2A1.7 1.7 0 0 0 2.5 3.7v4.6c0 .7.4 1.3 1.1 1.5"></path>' +
      "</svg>";

    var ICON_CHECK =
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M3.5 8.4l3 3 6-6.2"></path>' +
      "</svg>";

    var ICON_CROSS =
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M4.2 4.2l7.6 7.6M11.8 4.2l-7.6 7.6"></path>' +
      "</svg>";

    var CSS = [
      "table > caption." + CAPTION_CLASS + "{caption-side:top;position:sticky;right:0;width:100%;height:28px;margin:0;padding:0;line-height:0;text-align:right;border:0;z-index:2}",
      "table > caption." + CAPTION_CLASS + " > ." + GROUP_CLASS + "{position:sticky;right:0;margin-left:auto;display:inline-flex;align-items:center;gap:2px;padding:3px;border-radius:10px;border:1px solid var(--dsw-alias-border-l3,rgba(255,255,255,.14));background:var(--dsw-alias-bg-layer-3,rgba(33,33,36,.94));box-shadow:0 8px 24px rgba(0,0,0,.22),0 1px 2px rgba(0,0,0,.16);-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);opacity:0;transform:translateY(2px);pointer-events:none;transition:opacity .12s ease,transform .12s ease;white-space:nowrap}",
      "table:hover > caption." + CAPTION_CLASS + " > ." + GROUP_CLASS + ",table:focus-within > caption." + CAPTION_CLASS + " > ." + GROUP_CLASS + ",caption." + CAPTION_CLASS + ":focus-within > ." + GROUP_CLASS + "{opacity:1;transform:none;pointer-events:auto}",
      "@media (hover:none){table > caption." + CAPTION_CLASS + " > ." + GROUP_CLASS + "{opacity:1;transform:none;pointer-events:auto}}",
      "." + BTN_CLASS + "{appearance:none;display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;padding:0;border:0;border-radius:7px;background:transparent;color:var(--dsw-alias-label-secondary,#a9a9ae);cursor:pointer;transition:background .12s ease,color .12s ease}",
      "." + BTN_CLASS + ":hover{background:var(--dsw-alias-fill-l2,rgba(255,255,255,.09));color:var(--dsw-alias-label-primary,#f5f5f7)}",
      "." + BTN_CLASS + ":focus-visible{outline:none;box-shadow:0 0 0 2px var(--dsw-alias-state-business-primary,#4d6bfe)}",
      "." + BTN_CLASS + " svg{width:15px;height:15px;display:block;pointer-events:none}",
      "." + BTN_CLASS + "[data-state=ok]{color:var(--dsw-alias-state-success-primary,#3fb950)}",
      "." + BTN_CLASS + "[data-state=err]{color:var(--dsw-alias-state-error-primary,#f85149)}",
      "." + BTN_CLASS + "[data-state=busy]{opacity:.6}",
      "." + TOAST_CLASS + "{position:fixed;left:0;top:0;z-index:2147483000;padding:6px 10px;border-radius:8px;border:1px solid var(--dsw-alias-border-l3,rgba(255,255,255,.14));background:var(--dsw-alias-bg-overlay,rgba(24,24,27,.95));color:var(--dsw-alias-label-primary,#f5f5f7);font:12px/1.45 var(--dsw-font-family-sans,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif);box-shadow:0 10px 30px rgba(0,0,0,.28);opacity:0;transform:translate(-50%,4px);transition:opacity .15s ease,transform .15s ease;pointer-events:none;white-space:nowrap}",
      "." + TOAST_CLASS + '[data-show="1"]{opacity:1;transform:translate(-50%,0)}'
    ].join("\n");

    function injectStyle() {
      if (document.head.querySelector("style[" + STYLE_ATTR + "]") !== null) return;
      var style = document.createElement("style");
      style.setAttribute(STYLE_ATTR, "");
      style.textContent = CSS;
      document.head.appendChild(style);
    }

    /* ---------------------------------------------------------------- 文案 --- */

    function cellText(cell) {
      var text = typeof cell.innerText === "string" ? cell.innerText : cell.textContent || "";
      return text.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
    }

    function readRows(table) {
      var rows = [];
      for (var index = 0; index < table.rows.length; index += 1) {
        var row = table.rows[index];
        var cells = [];
        for (var cell = 0; cell < row.cells.length; cell += 1) cells.push(cellText(row.cells[cell]));
        rows.push(cells);
      }
      return rows;
    }

    function rowsToMarkdown(rows) {
      if (rows.length === 0) return "";
      var width = 0;
      for (var index = 0; index < rows.length; index += 1) width = Math.max(width, rows[index].length);
      var line = function (row) {
        var cells = [];
        for (var cell = 0; cell < width; cell += 1) {
          var value = cell < row.length ? row[cell] : "";
          cells.push(value.replace(/\|/g, "\\|"));
        }
        return "| " + cells.join(" | ") + " |";
      };
      var separator = [];
      for (var column = 0; column < width; column += 1) separator.push("---");
      var output = [line(rows[0]), "| " + separator.join(" | ") + " |"];
      for (var rest = 1; rest < rows.length; rest += 1) output.push(line(rows[rest]));
      return output.join("\n");
    }

    /* -------------------------------------------------------------- 剪贴板 --- */

    function sheetText(table) {
      return readRows(table).map(row => row.map(value =>
        /^[=+@-]/u.test(value) && !/^-\d+(\.\d+)?$/u.test(value) ? "'" + value : value
      ).join("\t")).join("\n");
    }

    var toastNode = null;
    var toastTimer = 0;

    function toast(anchor, message) {
      if (toastNode === null || !toastNode.isConnected) {
        toastNode = document.createElement("div");
        toastNode.className = TOAST_CLASS;
        document.body.appendChild(toastNode);
      }
      var rect = anchor.getBoundingClientRect();
      toastNode.textContent = message;
      toastNode.style.left = Math.round(rect.left + rect.width / 2) + "px";
      toastNode.style.top = Math.round(rect.bottom + 10) + "px";
      toastNode.setAttribute("data-show", "1");
      window.clearTimeout(toastTimer);
      toastTimer = window.setTimeout(function () {
        if (toastNode !== null) toastNode.setAttribute("data-show", "0");
      }, 1500);
    }

    function flash(button, ok, message) {
      var previous = button.dataset.dtcAct === "sheet" ? ICON_SHEET : ICON_COPY;
      var state = ok ? "ok" : "err";
      delete button.dataset.dtcBusy;
      button.dataset.state = state;
      button.innerHTML = ok ? ICON_CHECK : ICON_CROSS;
      toast(button, message);
      window.setTimeout(function () {
        if (button.dataset.state !== state) return;
        delete button.dataset.state;
        button.innerHTML = previous;
      }, 1300);
    }

    /* --------------------------------------------------------------- 工具条 --- */

    function makeButton(action, icon, label) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = BTN_CLASS;
      button.dataset.dtcAct = action;
      button.title = label;
      button.setAttribute("aria-label", label);
      button.innerHTML = icon;
      return button;
    }

    function decorate(table) {
      if (table.querySelector("caption." + CAPTION_CLASS) !== null) return;
      var caption = document.createElement("caption");
      caption.className = CAPTION_CLASS;
      var group = document.createElement("span");
      group.className = GROUP_CLASS;
      group.setAttribute("role", "toolbar");
      group.setAttribute("aria-label", t("toolbar"));
      group.appendChild(makeButton("sheet", ICON_SHEET, t("sheet")));
      group.appendChild(makeButton("markdown", ICON_COPY, t("markdown")));
      caption.appendChild(group);
      table.insertBefore(caption, table.firstChild);
      table.setAttribute(DONE_ATTR, "1");
    }

    function isMarkdownTable(table) {
      if (table.closest("pre, code, [contenteditable='true']") !== null) return false;
      if (table.closest(TABLE_HOST) === null) return false;
      return table.rows.length > 0;
    }

    function visit(event) {
      const table = event.target instanceof Element && event.target.closest("table");
      if (table && isMarkdownTable(table)) decorate(table);
    }
    async function runAction(button, table) {
      if (button.dataset.dtcBusy === "1") return;
      var action = button.dataset.dtcAct;
      button.dataset.dtcBusy = "1";
      button.dataset.state = "busy";
      var ok = false;
      var message = "";
      try {
        const text = action === "sheet" ? sheetText(table) : rowsToMarkdown(readRows(table));
        await window.navigator.clipboard.writeText(text);
        ok = true;
        message = t("copied");
      } catch {
        ok = false;
        message = t("failed");
      }
      if (button.dataset.state === "busy") delete button.dataset.state;
      flash(button, ok, message);
    }

    function onClick(event) {
      var target = event.target;
      var button = target instanceof Element ? target.closest("." + BTN_CLASS) : null;
      if (!event.isTrusted || button === null || !button.closest("caption." + CAPTION_CLASS)) return;
      var table = button.closest("table");
      if (table === null) return;
      event.preventDefault();
      void runAction(button, table);
    }

    /* --------------------------------------------------------------- 生命周期 --- */

    function apply(ctx) {
      injectStyle();
      document.addEventListener("pointerover", visit, true);
      document.addEventListener("focusin", visit, true);
      document.addEventListener("click", onClick, true);
      var dispose = function () {
        document.removeEventListener("pointerover", visit, true);
        document.removeEventListener("focusin", visit, true);
        document.removeEventListener("click", onClick, true);
        window.clearTimeout(toastTimer);
        if (toastNode !== null) {
          toastNode.remove();
          toastNode = null;
        }
        var style = document.head.querySelector("style[" + STYLE_ATTR + "]");
        if (style !== null) style.remove();
        var captions = document.querySelectorAll("caption." + CAPTION_CLASS);
        for (var index = 0; index < captions.length; index += 1) captions[index].remove();
        var marked = document.querySelectorAll("table[" + DONE_ATTR + "]");
        for (var markedIndex = 0; markedIndex < marked.length; markedIndex += 1) marked[markedIndex].removeAttribute(DONE_ATTR);
      };

      ctx.effect(function () {
        return dispose;
      }, "dsh-table-copy: markdown table hover toolbar");
    }

    exports.name = "dsh-table-copy";
    exports.inject = [];
    exports.apply = apply;
    return module.exports;
  }
});
