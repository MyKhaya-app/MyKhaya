import type { Metadata } from "next";

export function metadataForSurface(platformSurface: boolean, productionBuild = false): Metadata {
  const metadata: Metadata = {
    title: { default: "MyKhaya", template: "%s · MyKhaya" },
    description: "Your family's digital home",
  };
  if (!platformSurface && productionBuild) {
    metadata.other = { "apple-itunes-app": "app-id=6819078653" };
  }
  if (!platformSurface) {
    metadata.manifest = "/manifest.webmanifest";
    metadata.appleWebApp = { title: "MyKhaya", statusBarStyle: "default" };
    metadata.icons = { apple: "/images/mykhaya-apple-icon.png" };
  }
  return metadata;
}
