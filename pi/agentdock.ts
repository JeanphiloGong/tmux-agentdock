import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { randomUUID } from "node:crypto";

export default function agentdock(pi: ExtensionAPI) {
	const pane = process.env.TMUX_PANE ?? "";
	if (!process.env.TMUX || !/^%\d+$/.test(pane)) return;

	let generation = "";
	let sessionId = "";
	let sessionFile = "";
	let summary = "";

	async function bridge(action: "start" | "settled" | "stop", signal?: AbortSignal) {
		if (!generation || !sessionId || action !== "stop" && !sessionFile) return;
		const args = action === "stop"
			? ["pi-stop", pane, sessionId, generation]
			: ["pi-" + action, pane, sessionFile, sessionId, generation, String(process.pid)];
		if (action === "settled") args.push(summary);
		try {
			await pi.exec("agentdock", args, { signal, timeout: 3500, maxBuffer: 65536 });
		} catch {
			// AgentDock is a side-channel; lifecycle failures must not interrupt Pi.
		}
	}

	pi.on("session_start", async (_event, ctx) => {
		generation = randomUUID();
		sessionId = ctx.sessionManager.getSessionId();
		sessionFile = ctx.sessionManager.getSessionFile() ?? "";
		await bridge("start");
	});

	pi.on("agent_end", ({ messages }) => {
		const reply = messages.findLast((message) => message.role === "assistant");
		const text = reply?.content.find((part) => part.type === "text" && part.text.trim());
		summary = text?.type === "text" ? text.text.trim().split(/[\r\n]/, 1)[0].replaceAll("\0", " ").slice(0, 160) : "";
	});

	pi.on("agent_settled", async (event) => {
		if (!event.aborted) await bridge("settled");
	});

	pi.on("session_shutdown", async () => {
		await bridge("stop");
		generation = "";
		sessionId = "";
		sessionFile = "";
	});
}
