import type { ReactNode } from "react";

// [title](https://…), the only link form chat answers use; the title may hold one pair of brackets.
const LINK = /^\[((?:[^[\]]|\[[^[\]]*\])+)\]\(http(s?):\/\/([^\s()]+)\)$/;

// The address after "https://", with anything unsafe in a URL escaped; what is already escaped stays as it is.
function escaped(address: string) {
  try {
    return encodeURI(address).replace(/%25/g, "%");
  } catch {
    return null; // not valid text
  }
}

function inline(text: string): ReactNode[] {
  const parts = text.split(
    /(\[(?:[^[\]]|\[[^[\]]*\])+\]\(https?:\/\/[^\s()]+\)|\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g,
  );
  return parts.filter(Boolean).map((part, index) => {
    const link = part.match(LINK);
    if (link) {
      const title = link[1].replace(/\*\*|`/g, "");
      const address = escaped(link[3]);
      if (address === null) return title;
      return (
        // The scheme is written here, never taken from the text, so no other kind can appear.
        <a
          key={index}
          href={link[2] ? `https://${address}` : `http://${address}`}
          target="_blank"
          rel="noopener noreferrer"
        >
          {title}
        </a>
      );
    }
    if (part.startsWith("**") && part.endsWith("**"))
      return <strong key={index}>{inline(part.slice(2, -2))}</strong>;
    if (part.startsWith("`") && part.endsWith("`"))
      return <code key={index}>{part.slice(1, -1)}</code>;
    if (part.startsWith("*") && part.endsWith("*"))
      return <em key={index}>{inline(part.slice(1, -1))}</em>;
    return part;
  });
}

export function MarkdownText({ content }: { content: string }) {
  const blocks = content.trim().split(/\n\s*\n/).filter(Boolean);
  return (
    <div className="markdown-text">
      {blocks.map((block, index) => {
        const lines = block.split("\n");
        if (lines.every((line) => /^[-*]\s+/.test(line)))
          return (
            <ul key={index}>
              {lines.map((line, item) => (
                <li key={item}>{inline(line.replace(/^[-*]\s+/, ""))}</li>
              ))}
            </ul>
          );
        const heading = lines[0].match(/^(#{1,3})\s+(.+)$/);
        if (heading) {
          const text = inline(heading[2]);
          if (heading[1].length === 1) return <h3 key={index}>{text}</h3>;
          return <h4 key={index}>{text}</h4>;
        }
        return (
          <p key={index}>
            {lines.flatMap((line, lineIndex) =>
              lineIndex ? [<br key={lineIndex} />, ...inline(line)] : inline(line),
            )}
          </p>
        );
      })}
    </div>
  );
}
