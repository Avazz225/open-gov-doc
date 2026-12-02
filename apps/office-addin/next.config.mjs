import path from "node:path";

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Konzept 8/3.3a: statischer Export wie jede andere Frontend-App dieses
  // Projekts (ADR 0006) - der Taskpane ist eine gewöhnliche Webseite, die
  // Office per iframe innerhalb des Add-in-Hosts lädt, kein eigener Server.
  output: "export",
  trailingSlash: true,
  images: {
    unoptimized: true,
  },
  // libs/dms-a11y (P105-S25) lives outside this app: resolve its bare
  // imports against this app's node_modules, as the other apps do for
  // libs/dms-showcase.
  webpack: (config) => {
    config.resolve.modules = [...(config.resolve.modules ?? ["node_modules"]), path.resolve("node_modules")];
    return config;
  },
};

export default nextConfig;
