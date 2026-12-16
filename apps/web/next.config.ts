import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  eslint: {
    ignoreDuringBuilds: true,
  },
  poweredByHeader: false,
  compress: true,
  productionBrowserSourceMaps: false,

  outputFileTracingRoot: path.join(
    __dirname,
    "../..",
  ),

  experimental: {
    ...(process.env.WF_DOCKER_BUILD === "1" ? { cpus: 2 } : {}),
    optimizePackageImports: [
      "lucide-react",
      "date-fns",
    ],
  },

  async rewrites() {
    const origin = process.env.WF_API_ORIGIN || "http://127.0.0.1:8001";
    const destination = origin + "/api/v1/:path*";
    return [
      { source: "/backend/:path*", destination },
      ...(process.env.WF_API_ORIGIN
        ? [{ source: "/api/v1/:path*", destination }]
        : []),
    ];
  },

  async headers() {
    return [
      {
        source: "/:path*",

        headers: [
          {
            key:
              "X-Content-Type-Options",
            value: "nosniff",
          },
          {
            key:
              "X-Frame-Options",
            value: "SAMEORIGIN",
          },
          {
            key:
              "Referrer-Policy",
            value:
              "strict-origin-when-cross-origin",
          },
          {
            key:
              "Permissions-Policy",
            value:
              "camera=(self), microphone=(self), geolocation=(), payment=(), usb=()",
          },
        ],
      },
    ];
  },
};

export default nextConfig;
