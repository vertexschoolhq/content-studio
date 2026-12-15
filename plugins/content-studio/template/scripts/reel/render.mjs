// Render one composition to out/<Id>.mp4 with the house settings.
//
//   npm run render:reel -- <CompositionId> [any extra `remotion render` flags]
//
// e.g. npm run render:reel -- ReelTemplate --frames=0-120
import { spawnSync } from "child_process";

const [id, ...extra] = process.argv.slice(2);
if (!id || id.startsWith("-")) {
  console.error(
    "Usage: npm run render:reel -- <CompositionId> [extra remotion flags]",
  );
  process.exit(1);
}

const { status } = spawnSync(
  "npx",
  [
    "remotion",
    "render",
    "src/index.ts",
    id,
    `out/${id}.mp4`,
    "--codec=h264",
    "--crf=18",
    ...extra,
  ],
  { stdio: "inherit", shell: true },
);
process.exit(status ?? 1);
