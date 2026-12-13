import Link from "next/link";
export default function EmptyInbox({ search, label }: { search: boolean; label: string }) {
  return <div className="empty">
    <svg aria-hidden="true" width="212" height="144" viewBox="0 0 212 144" fill="none">
      <defs>
        <linearGradient id="paper" x2=".8" y2="1">
          <stop stopColor="#fff"/><stop offset="1" stopColor="#eceaff"/>
        </linearGradient>
        <linearGradient id="fold" x2="0" y2="1">
          <stop stopColor="#a59afc"/><stop offset="1" stopColor="#7664e8"/>
        </linearGradient>
      </defs>
      <ellipse cx="107" cy="126" rx="54" ry="5" fill="#eceafb"/>
      <path d="M14 81C-1 24 99 72 84 28S209 14 189 78" stroke="#c4bdf5" strokeDasharray="4 5"/>
      <g transform="rotate(-8 104 73)">
        <path d="M56 58L97 24Q104 18 111 24L153 58V107Q153 115 145 115H64Q56 115 56 107Z" fill="#6954d6"/>
        <rect x="67" y="34" width="75" height="66" rx="7" fill="url(#paper)" stroke="#cec8fc"/>
        <path d="M80 49H111M80 58H128M80 67H119" stroke="#c7c0f8" strokeWidth="4" strokeLinecap="round"/>
        <path d="M56 58L104 88L153 58V107Q153 115 145 115H64Q56 115 56 107Z" fill="url(#fold)"/>
        <path d="M57 110L98 79Q104 75 110 79L152 110Q151 115 145 115H64Q58 115 57 110Z" fill="#9486f7"/>
      </g>
      <path d="M162 13Q163 24 174 25Q163 26 162 37Q161 26 150 25Q161 24 162 13M34 76Q35 83 42 84Q35 85 34 92Q33 85 26 84Q33 83 34 76" fill="#f8b64b"/>
      <circle cx="46" cy="34" r="4" fill="#a696ff"/><circle cx="174" cy="94" r="3" fill="#58bfa2"/>
    </svg>
    <h2>{search ? "No matching messages" : label === "Inbox" ? "Your inbox is empty" : "Nothing here yet"}</h2>
    <p>{search ? "Try another search or clear your filters." : label === "Inbox"
      ? "Customer emails will appear here when they’re added."
      : "There are no messages in this view."}</p>
    {(search || label !== "Inbox") && <Link href="/">Back to inbox</Link>}
  </div>;
}
