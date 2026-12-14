import type { Settings } from "@/lib/config";
import type { Composition } from "@/schemas/draft";
import type { Triage } from "@/schemas/triage";

export function wording(c: Triage, passages: string[], warnings: Set<string>, config: Settings) {
  const financial = warnings.has("FINANCIAL_RISK");
  const concern = financial || c.category === "complaint" || c.category === "bug_report" ||
    ["ANGRY", "FRUSTRATED"].includes(c.sentiment);
  const openings = concern
    ? ["I’m sorry for the frustration this has caused.", "Thank you for bringing this concern to our attention."]
    : ["Thanks for getting in touch.", "Thank you for your message."];
  let closings: string[] = [];
  if (financial) {
    closings = warnings.has("FINANCIAL_AUTHORIZATION")
      ? ["This request needs an individual review before any changes can be confirmed."]
      : ["This payment concern needs a review by our team. Please don’t share card details by email."];
  } else if (warnings.size) {
    closings = ["I don’t have enough verified information to answer fully. This needs a team review.",
      "A team review is needed before I can confirm the remaining details."];
  } else if (!passages.length) {
    switch (c.category) {
      case "quote":
      case "new_project":
        closings = ["Could you share your priorities, intended scope and any timing constraints?",
          "Which outcomes and requirements are most important for this project?"];
        break;
      case "bug_report":
        closings = ["Could you share the steps that led to the issue and any error message, without private details?"];
        break;
      case "follow_up":
        closings = ["Is there a particular outstanding item you’d like us to focus on?"];
        break;
      default:
        closings = ["Could you share a little more about the outcome you’re looking for?"];
    }
  }
  const required = [...new Set(passages)];
  const mock = {
    opening: openings[config.INBOX_TONE === "formal" ? 1 : 0]!,
    paragraphs: [...required, ...closings.slice(0, 1)],
  };
  return { openings, required, closings, mock };
}

export function validReply(reply: Composition, menu: ReturnType<typeof wording>) {
  const parts = [...reply.paragraphs];
  if (menu.closings.length && !menu.closings.includes(parts.pop() ?? "")) return false;
  return menu.openings.includes(reply.opening) && parts.length === menu.required.length &&
    menu.required.every(line => parts.includes(line));
}

export function assemble(reply: Composition, config: Settings) {
  const greeting = config.INBOX_TONE === "warm" ? "Hi," : "Hello,";
  const signoff = config.INBOX_SIGN_OFF + "\n" + config.INBOX_COMPANY;
  return [greeting, reply.opening, ...reply.paragraphs, signoff].join("\n\n");
}
