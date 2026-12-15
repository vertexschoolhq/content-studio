// the creator's Content Studio notes, for Claude. Run from the repo root:
//
//   node studio/notes.mjs                              reels that have notes waiting
//   node studio/notes.mjs "God of War Kratos"          that reel's open notes
//   node studio/notes.mjs "God of War Kratos" --all    every note, with replies
//   node studio/notes.mjs fixed "God of War Kratos" 3 "Moved the card above the caption"
//   node studio/notes.mjs reply "God of War Kratos" 3 "Which picture? The talk only has these two"
//
// A reel is its folder name (or a unique part of it), its sb- key, or a composition id.
// After fixing a note, mark it fixed with one line saying what changed: the creator checks it in the studio.
import { findStoryReel, loadNotes, noteCounts, updateNote } from "./lib.mjs";

const args = process.argv.slice(2);
const keyOf = (query) => findStoryReel(query)?.key ?? query;

const show = (query, all) => {
  const reel = findStoryReel(query);
  const { notes } = loadNotes(keyOf(query));
  const list = notes.filter((n) => all || n.status === "open");
  console.log(`${reel?.title ?? query}: ${list.length} ${all ? "notes" : "open notes"}${reel ? ` (staged as ${reel.key})` : ""}`);
  for (const n of list) {
    const where = n.mark ? (n.mark.w ? `  box x=${n.mark.x} y=${n.mark.y} ${n.mark.w}x${n.mark.h}` : `  at x=${n.mark.x} y=${n.mark.y}`) : "";
    const still = n.stillThere ? `  STILL THERE x${n.stillThere}` : "";
    console.log(`\n#${n.id}  ${n.time} (frame ${n.frame})${n.beat ? `  beat ${n.beat}` : ""}${where}${all ? `  [${n.status}]` : ""}${still}`);
    if (n.line) console.log(`  line: "${n.line}"`);
    if (n.onScreen) console.log(`  on screen: ${n.onScreen}`);
    console.log(`  note: ${n.text}`);
    if (n.reply) console.log(`  last reply: ${n.reply}`);
  }
};

try {
  if (args[0] === "fixed") {
    const [, query, id, ...reply] = args;
    if (!query || !id || !reply.length) throw new Error('Usage: node studio/notes.mjs fixed "<reel>" <id> "<what changed>"');
    const note = updateNote(keyOf(query), id, { status: "fixed", reply: reply.join(" ") });
    console.log(`#${note.id} marked fixed: ${note.reply}`);
  } else if (args[0] === "reply") {
    // Not fixed: the note stays open and the studio shows why on the card.
    const [, query, id, ...reply] = args;
    if (!query || !id || !reply.length) throw new Error('Usage: node studio/notes.mjs reply "<reel>" <id> "<why it is not fixed>"');
    const note = updateNote(keyOf(query), id, { reply: reply.join(" ") });
    console.log(`#${note.id} still open, reply saved: ${note.reply}`);
  } else if (args[0]) {
    show(args[0], args.includes("--all"));
  } else {
    const counts = Object.entries(noteCounts());
    if (!counts.length) console.log("No notes yet.");
    for (const [key, c] of counts) console.log(`${c.title}: ${c.open} open, ${c.fixed} waiting for the creator to check  (${key})`);
  }
} catch (err) {
  console.error(err.message);
  process.exit(1);
}
