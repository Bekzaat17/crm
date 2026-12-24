"use client";
import { useEffect, useState } from "react";
import { Copy, Download, ExternalLink } from "lucide-react";

const ARCHIVE = "/downloads/rehubpro-crm-extension.zip";
const INFO = "/downloads/extension.json";
const EXTENSIONS_PAGE = "chrome://extensions";
// Ссылка на Chrome Web Store задаётся при сборке, когда расширение опубликовано.
const STORE_URL = process.env.NEXT_PUBLIC_EXTENSION_STORE_URL || "";

type ArchiveInfo = { version: string; origin: string; built_at: string };
type ArchiveState = ArchiveInfo | "missing" | null;

function useArchiveInfo(): ArchiveState {
  const [state, setState] = useState<ArchiveState>(null);
  useEffect(() => {
    let active = true;
    fetch(INFO, { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : "missing"))
      .catch(() => "missing" as const)
      .then((value: ArchiveState) => {
        if (active) setState(value);
      });
    return () => {
      active = false;
    };
  }, []);
  return state;
}

function CopyAddress() {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="text-button"
      onClick={() =>
        void navigator.clipboard.writeText(EXTENSIONS_PAGE).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        })
      }
    >
      <Copy size={14} aria-hidden />
      {copied ? "Скопировано" : EXTENSIONS_PAGE}
    </button>
  );
}

function ManualSteps() {
  return (
    <ol className="install-steps">
      <li>
        Скачайте архив и распакуйте его в постоянную папку — не удаляйте её.
      </li>
      <li>
        Откройте в Google Chrome адрес <CopyAddress /> (вставьте в адресную
        строку).
      </li>
      <li>Включите «Режим разработчика» справа вверху.</li>
      <li>
        Нажмите «Загрузить распакованное расширение» и выберите распакованную
        папку.
      </li>
      <li>
        Закрепите значок RehubPro (иконка пазла на панели), нажмите на него и
        выберите «Войти в RehubPro CRM».
      </li>
    </ol>
  );
}

export function ExtensionInstall() {
  const archive = useArchiveInfo();
  return (
    <article className="card">
      <div className="section-title">
        <h2>Установка расширения для Chrome</h2>
      </div>
      <p className="card-intro">
        Расширение работает одновременно во всех открытых вкладках WhatsApp Web,
        Telegram Web и Instagram. Установите его на каждом компьютере, где
        сотрудники переписываются с клиентами.
      </p>
      {STORE_URL && (
        <div className="install-actions">
          <a
            className="button primary"
            href={STORE_URL}
            target="_blank"
            rel="noopener noreferrer"
          >
            <ExternalLink size={16} aria-hidden />
            Установить из Chrome Web Store
          </a>
        </div>
      )}
      {archive === null ? null : archive === "missing" ? (
        !STORE_URL && (
          <p className="small form-note">
            Архив расширения на сервере ещё не собран. Администратору: в папке
            extension выполнить <code>CRM_URL=адрес-CRM npm run package</code>.
          </p>
        )
      ) : archive.origin !== window.location.origin ? (
        <p className="small form-note">
          Для этого адреса CRM пока нет архива. Попросите администратора собрать
          расширение для {window.location.origin}.
        </p>
      ) : (
        <>
          {STORE_URL && (
            <p className="small muted">
              Если магазин недоступен, установите вручную:
            </p>
          )}
          <div className="install-actions">
            <a
              className={`button ${STORE_URL ? "secondary" : "primary"}`}
              href={ARCHIVE}
              download
            >
              <Download size={16} aria-hidden />
              Скачать расширение
            </a>
            <span className="small muted">Версия {archive.version}</span>
          </div>
          <ManualSteps />
          <p className="small form-note">
            Обновление: скачайте новый архив, замените файлы в той же папке и
            нажмите «Обновить» на странице расширений. Chrome может показывать
            напоминание о режиме разработчика — это ожидаемо для установки не из
            магазина.
          </p>
        </>
      )}
    </article>
  );
}
