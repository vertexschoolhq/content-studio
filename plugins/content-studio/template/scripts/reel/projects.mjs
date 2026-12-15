// Per-reel overrides for scripts/reel/*. A reel needs an entry here ONLY if it
// differs from the defaults in lib.mjs projectConfig():
//
//   vo       "vo.mp3"              file in public/<reel>/ whose audio is the voiceover
//   model    "base.en"             whisper.cpp model ("small" when base.en mishears)
//   rawFile  "vo-words-raw.json"   transcribe output, in public/<reel>/
//   fps      60
//   srcDir   "src/<reel>"          where script.txt lives and vo.gen.ts is written
//   align    { folds, spoken, onsets, ends }   whisper -> script matching rules
//
// align.folds   two whisper words that are one script token, e.g. "Z" "Brush" -> "ZBrush"
// align.spoken  normalized script/whisper spelling -> one shared form, e.g. 11 -> "eleven"
// align.onsets  { word: ms } when whisper times a word wrong (check by ear, then pin it)
// align.ends    { word: ms } the same for where a word stops

export const PROJECTS = {};
