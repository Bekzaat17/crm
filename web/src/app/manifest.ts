import type { MetadataRoute } from "next";

/** CRM как приложение на телефоне: ярлык на главном экране, без адресной строки. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "RehubPro CRM",
    short_name: "RehubPro",
    description: "Заявки, переписка и сопровождение реабилитационного центра.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#f4f6fb",
    theme_color: "#2563eb",
    lang: "ru",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      {
        src: "/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
