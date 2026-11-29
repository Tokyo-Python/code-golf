import { check, fail, sleep } from "k6";
import { randomBytes } from "k6/crypto";
import { b64encode } from "k6/encoding";
import exec from "k6/execution";
import http from "k6/http";
import { Counter, Trend } from "k6/metrics";

const baseUrl = (__ENV.BASE_URL || "").replace(/\/$/, "");
const passcode = __ENV.CODE_GOLF_EVENT_PASSCODE;
const players = Number(__ENV.PLAYERS || "6");
const challenge = __ENV.CHALLENGE_ID || "double";
const source = __ENV.SOLUTION || "f=lambda n:n*2";
const challengePath = `/challenge/${challenge}`;
const requestOptions = { redirects: 0 };
const staggerSeconds = 0.35;
const submitters = Math.min(4, players);

if (!/^https?:\/\/[^/?#\s@]+$/.test(baseUrl) || !passcode) {
  throw new Error("Set BASE_URL to the rehearsal origin and CODE_GOLF_EVENT_PASSCODE to its passcode.");
}
if (!Number.isSafeInteger(players) || players < 1) {
  throw new Error("PLAYERS must be a positive integer.");
}
if (!/^[a-z0-9-]+$/.test(challenge) || Boolean(__ENV.CHALLENGE_ID) !== Boolean(__ENV.SOLUTION)) {
  throw new Error("Set CHALLENGE_ID and SOLUTION together for a custom challenge.");
}

const busyResponses = new Counter("judge_busy_responses");
const browseDuration = new Trend("browse_during_burst_ms", true);
const acceptedDuration = new Trend("accepted_submission_ms", true);

export const options = {
  scenarios: {
    rehearsal: {
      executor: "per-vu-iterations",
      vus: players,
      iterations: 1,
      maxDuration: `${Math.ceil(players * staggerSeconds) + 180}s`,
    },
  },
  thresholds: {
    checks: ["rate==1"],
    iterations: [`count==${players}`],
  },
};

export function setup() {
  return { runId: Date.now().toString(36) };
}

function verify(passed, label) {
  if (!check(passed, { [label]: (value) => value })) {
    fail(label);
  }
}

function get(path) {
  return http.get(`${baseUrl}${path}`, requestOptions);
}

function post(path, fields) {
  return http.post(`${baseUrl}${path}`, fields, requestOptions);
}

function csrf(response, form) {
  verify(response.status === 200, `form loads (HTTP ${response.status})`);
  const token = response.html().find(`${form} input[name="csrf"]`).attr("value");
  verify(Boolean(token), "form includes a CSRF token");
  return token;
}

function openChallenge() {
  const response = get(challengePath);
  verify(response.status === 200, `challenge loads (HTTP ${response.status})`);
  const page = response.html();
  verify(
    page.find("[aria-label='Leaderboard']").size() === 1 && page.find("[data-submit]").size() === 1,
    "signed-in challenge and leaderboard are available",
  );
  return response;
}

function submitSolution(token, player) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const response = post(`${challengePath}/submit`, { csrf: token, source });
    const busy = response.status === 503 && response.body.includes("Judge is busy.");
    busyResponses.add(Number(busy));
    if (busy) {
      if (attempt < 2) sleep(3 + player / 2);
      continue;
    }

    verify(response.status === 302, `submission redirects after judging (HTTP ${response.status})`);
    const result = openChallenge();
    verify(result.html().find("[role='status']").text().includes("Accepted"), "solution is accepted");
    acceptedDuration.add(response.timings.duration);
    return;
  }
  verify(false, "busy submission succeeds within two retries");
}

export default function ({ runId }) {
  const player = exec.vu.idInTest;
  sleep((player - 1) * staggerSeconds);

  const eventForm = get("/event-access");
  const unlocked = post("/event-access", { csrf: csrf(eventForm, "form"), passcode });
  verify(unlocked.status === 303, `event passcode unlocks the app (HTTP ${unlocked.status})`);

  const accountForm = get("/account/register");
  const registration = post("/account/register", {
    csrf: csrf(accountForm, "form"),
    name: `k6-${runId}-${player}`,
    password: b64encode(randomBytes(18)),
  });
  verify(registration.status === 302, `player registers (HTTP ${registration.status})`);
  const challengePage = openChallenge();

  const burstTime = exec.scenario.startTime + ((players - 1) * staggerSeconds + 5) * 1000;
  sleep(Math.max(0, (burstTime - Date.now()) / 1000));
  if (player <= submitters) {
    submitSolution(csrf(challengePage, "[data-editor]"), player);
    return;
  }

  for (let visit = 0; visit < 4; visit += 1) {
    browseDuration.add(openChallenge().timings.duration);
    sleep(1);
  }
}
