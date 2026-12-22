// Toothless Study Companion — Zero-build VS Code Extension (C++, Python, HTML, JS)
// Talks to the local Toothless FastAPI backend on http://127.0.0.1:8765

const vscode = require("vscode");
const http = require("http");

const API_HOST = "127.0.0.1";
const API_PORT = 8765;

const SUPPORTED_LANGS = new Set(["cpp", "c", "python", "html", "javascript", "javascriptreact", "typescript"]);

function apiRequest(method, path, bodyObj) {
  return new Promise((resolve, reject) => {
    const payload = bodyObj ? JSON.stringify(bodyObj) : null;
    const req = http.request(
      {
        hostname: API_HOST,
        port: API_PORT,
        path,
        method,
        headers: payload
          ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) }
          : { Accept: "application/json" },
        timeout: 120000,
      },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => {
          if (res.statusCode && res.statusCode >= 400) {
            return reject(new Error(`HTTP ${res.statusCode}: ${data.slice(0, 120)}`));
          }
          try {
            resolve(JSON.parse(data || "{}"));
          } catch (err) {
            reject(new Error(`Invalid JSON from Toothless backend: ${data.slice(0, 120)}`));
          }
        });
      }
    );
    req.on("error", reject);
    req.on("timeout", () => req.destroy(new Error("Request timed out")));
    if (payload) req.write(payload);
    req.end();
  });
}

function formatTokens(n) {
  if (!n) return "0";
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`;
}

function activate(context) {
  const diagnosticsCollection = vscode.languages.createDiagnosticCollection("toothless");
  context.subscriptions.push(diagnosticsCollection);

  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBar.command = "toothless.checkCode";
  statusBar.text = "$(sparkle) Toothless";
  statusBar.tooltip = "Click (or Ctrl+Alt+T) to ask Toothless to check your code";
  statusBar.show();
  context.subscriptions.push(statusBar);

  async function refreshStatusBar() {
    try {
      const stats = await apiRequest("GET", "/stats");
      const today = stats.today || {};
      const xp = (stats.study && stats.study.xp) || 0;
      statusBar.text = `$(sparkle) Toothless • ${formatTokens(today.total_tokens)} tok • ${xp} XP`;
    } catch {
      statusBar.text = "$(sparkle) Toothless (offline)";
    }
  }

  function applyInlineHints(document, selectionStartLine, issues) {
    if (!Array.isArray(issues)) return;
    const diags = issues
      .filter((it) => it && typeof it.message === "string")
      .map((it) => {
        const rawLine = Math.max(1, Number(it.line) || 1);
        const targetLine = Math.min(
          document.lineCount - 1,
          Math.max(0, selectionStartLine + rawLine - 1)
        );
        const lineText = document.lineAt(targetLine).text;
        const range = new vscode.Range(targetLine, 0, targetLine, Math.max(1, lineText.length));
        const sev =
          it.severity === "error"
            ? vscode.DiagnosticSeverity.Error
            : it.severity === "info"
            ? vscode.DiagnosticSeverity.Information
            : vscode.DiagnosticSeverity.Warning;
        const text = it.hint ? `${it.message} (Hint: ${it.hint})` : it.message;
        const diag = new vscode.Diagnostic(range, `[Toothless] ${text}`, sev);
        diag.source = "Toothless";
        return diag;
      });
    diagnosticsCollection.set(document.uri, diags);
  }

  async function runAction(action) {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      vscode.window.showInformationMessage("Open a C++, Python, HTML, or JS file first!");
      return;
    }

    const doc = editor.document;
    const lang = SUPPORTED_LANGS.has(doc.languageId) ? doc.languageId : doc.languageId || "python";
    const selection = editor.selection;
    const hasSelection = !selection.isEmpty;
    const code = hasSelection ? doc.getText(selection) : doc.getText();
    const startLine = hasSelection ? selection.start.line : 0;

    if (!code.trim()) {
      vscode.window.showInformationMessage("Toothless: nothing selected or file is empty!");
      return;
    }

    // Grab existing VS Code compiler/linter errors so Toothless has full context
    const existingDiags = vscode.languages
      .getDiagnostics(doc.uri)
      .filter((d) => d.source !== "Toothless")
      .slice(0, 10)
      .map((d) => `Line ${d.range.start.line + 1}: ${d.message}`);

    statusBar.text = `$(sync~spin) Toothless (${action})...`;

    try {
      const data = await apiRequest("POST", "/analyze", {
        action,
        language: lang === "javascriptreact" ? "javascript" : lang,
        code: code.slice(0, 12000),
        question: "",
        diagnostics: existingDiags,
      });

      const result = data.result || {};
      const tokens = data.tokens || {};
      const reply = result.reply || "Done!";
      const issues = result.issues || [];

      if (action === "check") {
        applyInlineHints(doc, startLine, issues);
      }

      const tokenNote = tokens.total_tokens ? ` [⚡ ${tokens.total_tokens} tokens]` : "";
      vscode.window.showInformationMessage(`Toothless: ${reply}${tokenNote}`);
      refreshStatusBar();
    } catch (err) {
      vscode.window.showWarningMessage(
        `Toothless backend offline! Run Start_All.bat or Run_Backend.bat. (${err.message})`
      );
      statusBar.text = "$(sparkle) Toothless (offline)";
    }
  }

  async function showStats() {
    try {
      const s = await apiRequest("GET", "/stats");
      const t = s.today || {};
      const st = s.study || {};
      vscode.window.showInformationMessage(
        `Toothless Stats — Today: ${t.total_tokens || 0} / ${t.daily_budget || 100000} tokens ` +
          `(${t.budget_percent || 0}%) • XP: ${st.xp || 0} • Streak: ${st.streak_days || 0}d`
      );
      refreshStatusBar();
    } catch {
      vscode.window.showWarningMessage("Toothless backend offline! Run Run_Backend.bat first.");
    }
  }

  context.subscriptions.push(
    vscode.commands.registerCommand("toothless.checkCode", () => runAction("check")),
    vscode.commands.registerCommand("toothless.giveHint", () => runAction("hint")),
    vscode.commands.registerCommand("toothless.explainCode", () => runAction("explain")),
    vscode.commands.registerCommand("toothless.quizMe", () => runAction("quiz")),
    vscode.commands.registerCommand("toothless.showStats", showStats)
  );

  refreshStatusBar();
  const pollTimer = setInterval(refreshStatusBar, 10000);
  context.subscriptions.push({ dispose: () => clearInterval(pollTimer) });
}

function deactivate() {}

module.exports = { activate, deactivate };
