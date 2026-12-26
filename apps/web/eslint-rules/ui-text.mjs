// Interface text belongs in lib/strings.ts. This rule reports text a person would
// read that is written anywhere else, and English left in the strings file itself.

// Text that may stay outside the strings file, or in English inside it, and why.
export const exceptions = [
  // Values the code compares or sends; nobody reads them.
  { text: "Enter", reason: "keyboard key name" },
  { text: "Home", reason: "keyboard key name" },
  { text: "End", reason: "keyboard key name" },
  // Shown as code, exactly as it is written in a file.
  { text: "recorded_at", reason: "CSV column name" },
  { text: "healthy.health-report.v1", reason: "report schema identifier" },
  {
    text: "recorded_at,heart_rate_bpm,steps\n2026-08-01T08:00:00Z,72,8000",
    reason: "example of CSV content",
  },
];

// Words that are written the same way in Chinese.
export const englishTerms = [
  { text: "Healthy", reason: "product name" },
  { text: "zh-TW", reason: "locale identifier" },
  { text: "Asia/Taipei", reason: "timezone identifier" },
  { text: "mmHg", reason: "unit" },
  { text: "mg/dL", reason: "unit" },
  { text: "MB", reason: "unit" },
  { text: "GB", reason: "unit" },
  { text: "AI", reason: "common abbreviation" },
  { text: "BMI", reason: "medical abbreviation used in Taiwan" },
  { text: "ALT", reason: "lab test name used on reports in Taiwan" },
  { text: "AST", reason: "lab test name used on reports in Taiwan" },
  { text: "LDL", reason: "lab test name used on reports in Taiwan" },
  { text: "HDL", reason: "lab test name used on reports in Taiwan" },
  { text: "CSV", reason: "file format" },
  { text: "zip", reason: "file format" },
  { text: "export.xml", reason: "name of the file the iPhone writes" },
  { text: "Apple", reason: "product name" },
  { text: "Watch", reason: "product name" },
  { text: "iPhone", reason: "product name" },
  { text: "App", reason: "common abbreviation" },
  { text: "PDF", reason: "file format" },
  { text: "JPEG", reason: "file format" },
  { text: "PNG", reason: "file format" },
  { text: "UTF-8", reason: "text encoding" },
  { text: "OCR", reason: "common abbreviation" },
  { text: "Tesseract", reason: "tool to install" },
  { text: "eng", reason: "Tesseract model to install" },
  { text: "chi_tra", reason: "Tesseract model to install" },
  { text: "pypdfium2", reason: "tool to install" },
  { text: "report-ocr", reason: "optional package group to install" },
  { text: "HEALTHY_OCR_TESSDATA_DIR", reason: "setting to change" },
];

const READ_ATTRIBUTES = new Set([
  "alt",
  "aria-description",
  "aria-label",
  "aria-roledescription",
  "aria-valuetext",
  "label",
  "placeholder",
  "title",
]);
const CODE_ATTRIBUTES = /^(className|id|key|href|htmlFor|name|role|type|accept|autoComplete|points|viewBox|data-.+|aria-(controls|describedby|labelledby))$/;

const HAN = /\p{Script=Han}/u;
const WORD = /[A-Za-z]{2,}/;
// Two words in a row, or one capitalised word: how a label or a sentence looks.
const PHRASE = /[A-Za-z]{2,}[^\sA-Za-z]*\s+[A-Za-z]{2,}|^[A-Z][a-z]+[.!?…]*$/;

const allowed = new Set(exceptions.map((exception) => exception.text));
const terms = new Set(englishTerms.map((term) => term.text));

function attributeName(node) {
  return node.name.type === "JSXNamespacedName"
    ? `${node.name.namespace.name}:${node.name.name.name}`
    : node.name.name;
}

// Whether this value is shown as it is, such as {done ? "Saved" : "Saving"}.
function isRendered(node) {
  let current = node;
  while (
    (current.parent.type === "ConditionalExpression" && current.parent.test !== current) ||
    (current.parent.type === "LogicalExpression" && current.parent.right === current)
  ) {
    current = current.parent;
  }
  return (
    current.parent.type === "JSXExpressionContainer" &&
    (current.parent.parent.type === "JSXElement" || current.parent.parent.type === "JSXFragment")
  );
}

function closestAttribute(node) {
  for (let current = node.parent; current; current = current.parent) {
    if (current.type === "JSXAttribute") {
      return attributeName(current);
    }
    if (current.type === "JSXElement" || current.type === "JSXFragment") {
      return null;
    }
  }
  return null;
}

function isCode(node) {
  const { parent } = node;
  return (
    /^(Import|Export)/.test(parent.type) ||
    parent.type === "TSLiteralType" ||
    (parent.type === "ExpressionStatement" && Boolean(parent.directive)) ||
    (parent.type === "Property" && parent.key === node && !parent.computed)
  );
}

export const uiText = {
  meta: {
    type: "problem",
    docs: { description: "Keep interface text in lib/strings.ts, in Traditional Chinese." },
    messages: {
      outside: "Move this interface text to lib/strings.ts: {{text}}",
      english: "Write this in Traditional Chinese, or list it as a term with a reason: {{text}}",
    },
    schema: [{ type: "object", properties: { stringsFile: { type: "boolean" } } }],
  },
  create(context) {
    if (context.options[0]?.stringsFile) {
      const check = (node, text) => {
        const left = text.split(/[^A-Za-z0-9_/.-]+/).filter(
          (word) => WORD.test(word) && !terms.has(word.replace(/^[./-]+|[./-]+$/g, "")),
        );
        if (left.length) {
          context.report({ node, messageId: "english", data: { text: left.join(" ") } });
        }
      };
      return {
        Literal(node) {
          if (typeof node.value === "string" && !isCode(node)) {
            check(node, node.value);
          }
        },
        TemplateElement(node) {
          check(node, node.value.cooked);
        },
      };
    }

    function check(node, text) {
      const trimmed = text.trim();
      if (!trimmed || allowed.has(trimmed) || isCode(node)) {
        return;
      }
      const attribute = closestAttribute(node);
      if (attribute && CODE_ATTRIBUTES.test(attribute)) {
        return;
      }
      const value = node.type === "TemplateElement" ? node.parent : node;
      const read =
        node.type === "JSXText" ||
        (attribute ? READ_ATTRIBUTES.has(attribute) : isRendered(value));
      if (HAN.test(trimmed) || (read ? WORD : PHRASE).test(trimmed)) {
        context.report({ node, messageId: "outside", data: { text: trimmed } });
      }
    }
    return {
      JSXText(node) {
        check(node, node.value);
      },
      Literal(node) {
        if (typeof node.value === "string") {
          check(node, node.value);
        }
      },
      TemplateElement(node) {
        check(node, node.value.cooked);
      },
    };
  },
};
