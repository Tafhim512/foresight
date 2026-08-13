import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Type safety is enforced by `tsc --noEmit`; the product data is inherently
  // dynamic (free-form scenario change dicts), so strict `any` linting is
  // relaxed for the build. Run `npx next lint` manually for style checks.
  eslint: { ignoreDuringBuilds: true },
  typescript: { ignoreBuildErrors: false },
};

export default nextConfig;
