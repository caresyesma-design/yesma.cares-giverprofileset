import { DurableObject } from "cloudflare:workers";

const PORT = 8080;
const ENV_KEYS = [
  "CLOUDFLARE_ACCOUNT_ID",
  "CLOUDFLARE_API_TOKEN",
  "AUTH_SESSION_SECRET",
  "LINE_AUTH_MODE",
  "LINE_CHANNEL_ID",
  "LINE_CHANNEL_SECRET",
  "LINE_CALLBACK_URL",
  "MOCK_LINE_USER_ID",
  "MOCK_CAREGIVER_ID",
  "GEMINI_API_KEY",
  "GEMINI_MODEL",
];

function containerEnv(source) {
  const env = {
    HOST: "0.0.0.0",
    PORT: String(PORT),
    D1_CARES_DATABASE_ID: source.D1_CARES_DATABASE_ID || "",
    D1_LINEBOT_DATABASE_ID: source.D1_LINEBOT_DATABASE_ID || "",
  };
  for (const key of ENV_KEYS) {
    const value = source[key];
    if (value) env[key] = String(value);
  }
  return env;
}

function rewriteRequestForContainer(request) {
  const url = new URL(request.url);
  url.protocol = "http:";
  url.host = "container";
  const forwarded = new Request(url, request);
  forwarded.headers.delete("host");
  return forwarded;
}

const INACTIVITY_TIMEOUT_MS = 30 * 60 * 1000;

async function startAndWaitForPort(container, env) {
  if (!container.running) {
    container.start({
      image: container.images.base,
      instance: "standard-2",
      enableInternet: true,
      env,
    });
  }
  await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);
  const port = container.getTcpPort(PORT);
  let lastError;
  for (let attempt = 0; attempt < 240; attempt++) {
    try {
      const response = await port.fetch("http://container/health");
      if (!response.ok) throw new Error(`Health check returned ${response.status}`);
      return port;
    } catch (error) {
      lastError = error;
      await scheduler.wait(1000);
    }
  }
  throw new Error("Container did not become ready", { cause: lastError });
}

export class GiverProfileContainer extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    const container = ctx.container;
    if (container?.running) {
      void ctx.blockConcurrencyWhile(() => container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS));
    }
  }

  async fetch(request) {
    const container = this.ctx.container;
    const restarted = await this.ctx.storage.get("restarted_after_d1_secrets");
    if (!restarted) {
      if (container.running) {
        await container.destroy("reload secrets");
      }
      await this.ctx.storage.put("restarted_after_d1_secrets", true);
    }
    const port = await startAndWaitForPort(container, containerEnv(this.env));
    return port.fetch(rewriteRequestForContainer(request));
  }
}

export default {
  async fetch(request, env) {
    // 固定同一個實例，讓上傳檔和本機備援在容器存活期間留在同一顆磁碟。
    return env.GIVER_PROFILE.getByName("giverprofileset").fetch(request);
  },
};
