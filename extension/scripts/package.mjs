import { CRM_URL } from "../dist/config.js";
import { execFileSync } from "node:child_process";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

// Архив для скачивания со страницы «Настройки → Расширение браузера».
// Запускается после npm run build с тем же CRM_URL, что и рабочая CRM.
const root = new URL("../", import.meta.url);
const dist = fileURLToPath(new URL("dist/", root));
const downloads = new URL("../web/public/downloads/", root);
const archive = fileURLToPath(new URL("rehubpro-crm-extension.zip", downloads));

const manifest = JSON.parse(
  await readFile(new URL("dist/manifest.json", root), "utf8"),
);
await mkdir(downloads, { recursive: true });
await rm(archive, { force: true });
execFileSync("zip", ["-r", "-X", "-q", archive, "."], { cwd: dist });
await writeFile(
  new URL("extension.json", downloads),
  JSON.stringify(
    {
      version: manifest.version,
      origin: CRM_URL,
      built_at: new Date().toISOString(),
    },
    null,
    2,
  ) + "\n",
);
console.log(`Архив расширения ${manifest.version}: web/public/downloads/`);
