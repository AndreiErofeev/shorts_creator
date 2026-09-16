import type { NextConfig } from "next";

const apiOrigin = process.env.VIDREZO_API_ORIGIN ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // Same-origin proxy, so the session cookie is a first-party cookie in every environment.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/:path*` }];
  },
};

export default nextConfig;
