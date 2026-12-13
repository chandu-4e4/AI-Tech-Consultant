"use client";

export default function ErrorPage() {
  return <main className="empty" role="alert"><h2>Couldn’t open the mailbox</h2>
    <p>Your email may be temporarily unavailable.</p>
    <button className="primary" onClick={() => location.reload()}>Try again</button></main>;
}
