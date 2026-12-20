// Small, safe markdown renderer for chat replies. Builds React elements only —
// never injects raw HTML — so AI or web text can't run scripts on the page.
import { Fragment, type ReactNode } from "react";

function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|(?<![\w*])\*[^*\s][^*]*?\*(?![\w*])|(?<!\w)_[^_\s][^_]*?_(?!\w)|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s)]+)/g;
  let last = 0, i = 0, m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0], k = `${key}-${i++}`;
    if (t.startsWith("**")) out.push(<strong key={k}>{t.slice(2, -2)}</strong>);
    else if (t.startsWith("*") || t.startsWith("_")) out.push(<em key={k}>{t.slice(1, -1)}</em>);
    else if (t.startsWith("`")) out.push(<code key={k}>{t.slice(1, -1)}</code>);
    else if (t.startsWith("[")) {
      const [, label, href] = t.match(/\[([^\]]+)\]\((.+)\)/)!;
      out.push(<a key={k} href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-accent underline underline-offset-2">{label}</a>);
    } else out.push(<a key={k} href={t} target="_blank" rel="noopener noreferrer nofollow" className="break-all text-accent underline underline-offset-2">{t}</a>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type ListItem = { text: string; sub: string[] };

export function Markdown({ text }: { text: string }) {
  const lines = text.replace(/\r/g, "").split("\n");
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; start: number; items: ListItem[] } | null = null;
  let para: string[] = [];
  const flushPara = () => { if (para.length) { blocks.push(<p key={`p${blocks.length}`}>{inline(para.join(" "), `p${blocks.length}`)}</p>); para = []; } };
  const flushList = () => {
    if (list) {
      const k = blocks.length;
      const items = list.items.map((it, j) => (
        <li key={j}>
          {inline(it.text, `l${k}-${j}`)}
          {it.sub.length > 0 && <ul>{it.sub.map((s, n) => <li key={n}>{inline(s, `l${k}-${j}-${n}`)}</li>)}</ul>}
        </li>
      ));
      // keep the real step numbers, so "5." after some sub-points still shows as 5
      blocks.push(list.ordered ? <ol key={`o${k}`} start={list.start}>{items}</ol> : <ul key={`u${k}`}>{items}</ul>);
      list = null;
    }
  };
  for (const raw of lines) {
    const line = raw.trimEnd().replace(/^\s*>\s?/, ""); // a quoted line ("> ...") reads as a normal line
    const bullet = line.match(/^(\s*)[-*•]\s+(.*)$/), num = line.match(/^(\s*)(\d+)[.)]\s+(.*)$/), head = line.match(/^#{1,4}\s+(.*)$/);
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      flushPara(); flushList();
      blocks.push(<hr key={`r${blocks.length}`} />);
    } else if (bullet && list && list.ordered && list.items.length && bullet[1].length >= 2) {
      // an indented point under a numbered step stays inside that step
      list.items[list.items.length - 1].sub.push(bullet[2]);
    } else if (bullet || num) {
      flushPara();
      const ordered = !!num;
      if (!list || list.ordered !== ordered) { flushList(); list = { ordered, start: num ? Number(num[2]) : 1, items: [] }; }
      list.items.push({ text: num ? num[3] : bullet![2], sub: [] });
    } else if (head) {
      flushPara(); flushList();
      blocks.push(<h4 key={`h${blocks.length}`}>{inline(head[1], `h${blocks.length}`)}</h4>);
    } else if (!line.trim()) {
      flushPara();
      // a blank line between numbered steps does not end the list
    } else { flushList(); para.push(line.trim()); }
  }
  flushPara(); flushList();
  return <div className="prose-chat">{blocks.map((b, i) => <Fragment key={i}>{b}</Fragment>)}</div>;
}
