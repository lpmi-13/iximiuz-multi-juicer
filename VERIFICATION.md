# Verification

## Private deployment

| Check | Default stock session | Free-profile stock session |
| --- | --- | --- |
| iximiuz run | `6b30411a730a12b3533406fc` | `6b3042cd730a12b353345e6b` |
| Effective guest resources | 4 vCPU, 9.8 GiB | 2 vCPU, 3.9 GiB |
| Lifetime allocated | 8 hours | 1 hour |
| SSH ready from CLI start | 5 s | 6 s |
| Cold image import check | 9 s | 10 s |
| Helm start to balancer and NodePort ready | 5 s | 4 s |
| Team creation through first successful Juice Shop page | 6.3 s | 6.3 s |

Both runs passed API admin sign-in, the Secure and HttpOnly cookie checks over the guest NodePort, and admin authorization. The signed-out HTTPS request to the default run returned a redirect. The owner’s signed-in Labs browser flow remains to be checked interactively. In the free-profile snapshot after provisioning one team, the VM had 3,054 MiB available memory, both pods had zero restarts, and the node reported no memory, disk, or PID pressure. The free-profile session ended before the optional second team check.

## Two-node benchmark smoke

A single paid, split-placement smoke used two VMs with 2 vCPU and 4,994 MiB each, Ubuntu 24.04.4 LTS, and K3s `v1.36.4+k3s1`. The balancer ran on `k3s-01` and both team pages were served by pods on `k3s-02`. The 15-second sample at 5 offered requests per second had 76 successful requests, zero failures, and zero dropped iterations. Scoreboard p95 was 206.4 ms and team page p95 was 210.0 ms.

Same-node and cross-node pod-IP echo p95 were 0.420 ms and 0.478 ms. The corresponding single-endpoint Service values were 0.667 ms and 0.735 ms. All four NetworkPolicy flows matched their allowed or denied expectation. The two VM throughput probes received about 192 and 194 Mbit/s.

For the worker reboot smoke, `bench-two` was moved to the server. The worker-side team recorded six missed probes and recovered to three consecutive passes in 12.5 seconds. The scoreboard and server-side team recorded zero failed probes, and both nodes returned Ready. The scoreboard was preserved at the fixture’s initial scores.

These samples verify the harness. The repeated tier matrix, sustained tests, and four- and eight-team rollout rehearsals remain pending. Raw outputs and placements are under `results/benchmark-smoke`.

## Spectator and artifacts

The synthetic leaderboard and a host-pinned caption rendered in headless Chromium. The read-only live collector found the real team's readiness through the private loopback tunnel. Fixture replay and captions survived a process restart. The authenticated receive endpoint accepted a sample relay batch twice and retained one copy of each event. The full two-playground spectator rehearsal and the source-to-display latency target remain to be measured.

The pinned application image built successfully, Helm lint and chart packaging passed, and bundle checksums matched. The optional rootfs was built locally. Remote publication and baked init on a fresh Labs VM remain pending.
