import type { MetadataRoute } from "next";

// Makes Vitta installable from the browser ("Add to home screen"). It opens on the daily
// glance, full screen. There is deliberately no offline mode: a cached screen would show
// old money figures as if they were current.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Vitta",
    short_name: "Vitta",
    description: "A calm companion for your money: where you stand, what's next.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    orientation: "portrait",
    background_color: "#f4f0e8",
    theme_color: "#214c3b",
    categories: ["finance"],
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
