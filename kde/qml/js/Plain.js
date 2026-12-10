.pragma library

// Text from other systems (names, hosts, groups, server messages, sync reports) shown through a
// Kirigami or Qt Quick Controls property that cannot be told textFormat: Text.PlainText (a
// PromptDialog's subtitle, an InlineMessage's text, a title, a tab or a button). Markup characters
// become look-alikes, so nothing renders as rich text, and the characters that hide or reorder text
// go (C0 except \n and \t, DEL, C1, the bidi embeddings and isolates, the left/right marks).
// Labels and headings set textFormat: Text.PlainText instead and need no escaping.
function plain(s) {
    if (s === undefined || s === null)
        return ""
    return String(s)
        .replace(/[\u0000-\u0008\u000B-\u001F\u007F-\u009F\u061C‎‏‪-‮⁦-⁩]/g, "")
        .replace(/&/g, "＆")
        .replace(/</g, "‹")
        .replace(/>/g, "›")
}
