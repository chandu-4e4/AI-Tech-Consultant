import type { Evidence } from "@/schemas/triage";

export function display(value: string) {
  const words = value.toLowerCase().replaceAll("_", " ");
  return words === "how to" ? "How-to" : words === "follow up" ? "Follow-up" :
    words.charAt(0).toUpperCase() + words.slice(1);
}

export function safeLink(raw: string | null) {
  if (!raw || !/^https?:\/\//i.test(raw)) return;
  try {
    const url = new URL(raw);
    if (!url.username && !url.password) return url.href;
  } catch { return; }
}

// Only render text nodes. Links come from independently checked citation metadata.
function plain(value: string) {
  return value.replace(/!?\[([^\]\n]{0,500})\]\([^)\n]*\)/g, "$1")
    .replace(/(?:https?:\/\/|www\.)\S+/gi, "")
    .replace(/<[^<>\n]{0,500}>/g, "").replace(/[*]{2}|__|~~|[\x60]/g, "").trim();
}

export function Readable({ text }: { text: string }) {
  return <div className="knowledge-text">{text.replace(/^Based on '[^\n]*?':\s*/, "")
    .split(/\r?\n/).map((line, i) => {
      const heading = /^\s*#{1,6}\s+/.test(line);
      const value = plain(line.replace(/^\s*(?:#{1,6}|>)\s+/, "").replace(/^\s*[-*+]\s+/, "• "));
      if (!value) return null;
      return heading ? <h4 key={i}>{value}</h4> : <p key={i}>{value}</p>;
    })}</div>;
}

export default function Knowledge({ evidence: kb }: { evidence: Evidence }) {
  const mock = kb.model_used === "OFFLINE MOCK MODE";
  return <>
    <h3>Knowledge Brain · {display(kb.confidence)} evidence confidence</h3>
    {!mock && <><strong>Knowledge response</strong><Readable text={kb.answer}/></>}
    {kb.citations.map((source, i) => {
      const href = safeLink(source.url);
      const title = plain(source.title) || "View source";
      return <blockquote key={i}>
        {href ? <a href={href} target="_blank" rel="noopener noreferrer">{title}</a> : <strong>{title}</strong>}
        <small>{source.category} / {source.folder} · Source excerpt</small>
        <Readable text={source.snippet}/>
        {source.image_captions.map((caption, n) => <small key={n}>{plain(caption)}</small>)}
      </blockquote>;
    })}
  </>;
}
