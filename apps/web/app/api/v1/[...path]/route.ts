import { NextRequest } from "next/server";

const API_ORIGIN = process.env.HEALTHY_API_ORIGIN ?? "http://127.0.0.1:8000";

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

async function proxy(request: NextRequest, context: RouteContext) {
  const { path } = await context.params;
  const query = request.nextUrl.search;
  const target = `${API_ORIGIN}/v1/${path.map(encodeURIComponent).join("/")}${query}`;
  const headers = new Headers();
  for (const name of [
    "accept",
    "content-type",
    "cookie",
    "origin",
    "referer",
    "sec-fetch-site",
    "x-csrf-token",
  ]) {
    const value = request.headers.get(name);
    if (value) {
      headers.set(name, value);
    }
  }
  const init: RequestInit & { duplex?: "half" } = {
    method: request.method,
    headers,
    redirect: "manual",
    cache: "no-store",
  };
  if (path.includes("apple-health")) {
    // An iPhone export can be hundreds of MB, so it passes through without being held here.
    // fetch keeps a copy of the whole body to send again after a redirect or a sign-in
    // prompt, unless neither can happen: that is what the last two settings say.
    init.body = request.body;
    init.duplex = "half";
    init.redirect = "error";
    init.window = null;
  } else if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = await request.arrayBuffer();
  }
  const upstream = await fetch(target, init);
  const responseHeaders = new Headers();
  for (const name of [
    "content-type", "vary", "content-disposition", "cache-control",
    "content-security-policy", "x-content-type-options", "referrer-policy",
    "x-healthy-error-code",
  ]) {
    const value = upstream.headers.get(name);
    if (value) {
      responseHeaders.set(name, value);
    }
  }
  for (const cookie of upstream.headers.getSetCookie()) {
    responseHeaders.append("set-cookie", cookie);
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
