# Multi Juicer on iximiuz Labs

## Public playground

Sign in to iximiuz Labs and start the [Multi Juicer playground](https://labs.iximiuz.com/playgrounds/multi-juicer-lab-800b1e4a). It installs Multi Juicer 10.5.0 on a single K3s node. It has room for four teams, each with its own Juice Shop. Whoever starts the playground is the admin of that session. Team members don't start anything. They only open the link the admin sends them.

You can also start the playground from an authenticated `labctl` session.

```bash
labctl playground start --open multi-juicer-lab-800b1e4a
```

### Invite your teams

The same steps appear in the **Terminal** tab when the playground opens.

1. Click **Expose Port** at the top right. Choose machine `k3s-01` and port `30080`, and set the access to **Public**. Copy the URL.
2. In the **Terminal** tab, run `team-links` with that URL and the team names you want. It creates the teams and prints a join link for each one.

   ```bash
   team-links https://YOUR-PUBLIC-URL red-team blue-team
   ```

3. Try a link in a private browser window. If it asks you to sign in to Labs, the port is still private, so expose it again with Public access.
4. Send each team its own link. Opening the link signs them in, with no team name, passcode, or Labs account needed.

Team names can be anything with 3 to 16 lowercase letters, numbers, or hyphens, starting and ending with a letter or number. `admin` is reserved for the admin sign-in.

| Command | What it does |
| --- | --- |
| `team-links` | Prints the links for all teams again |
| `team-links green-team` | Adds a team, using the URL from last time |
| `team-links --reset red-team` | Replaces a team's link. The old link stops working |
| `team-links --admin` | Prints your sign-in link for the admin page, where you can restart or delete teams |

### Who can get in

| What | Who can use it | How to treat it |
| --- | --- | --- |
| **Multi Juicer** tab | Only you, signed in to Labs | Don't share links copied from it. Others get a Labs sign-in page |
| Public URL | Anyone on the internet who has it | They can see the scoreboard, and can create a team while fewer than four exist. Create all four teams yourself to prevent that |
| Team link | Anyone who has it | It contains the team's passcode, so treat it like a password and send it privately |
| Admin link and terminal | Only you | Either one gives control over every team. The terminal also has root access to the VM |

- Resetting a link stops new people from joining with the old one. People who already joined stay signed in. To remove them, delete the team and create one with a different name.
- Juice Shop is vulnerable on purpose. Tell players not to enter real passwords or personal data.
- Each team has its own Juice Shop, and a NetworkPolicy lets only Multi Juicer connect to it. Teams still share one Kubernetes namespace and one VM, so this doesn't protect against someone breaking out of a container.
- Multi Juicer doesn't check who reports a solved challenge. A team that can run code in its own container can add fake solves for any team, so review the scores before awarding prizes.
- The links stop working when the playground ends. Stop it when your event is over.

### Publish a new version

You need Docker, logged in to GHCR with permission to push packages, and an authenticated `labctl`.

```bash
bash playground/iximiuz/publish.sh
```

The script builds the playground's disk image from `public-rootfs.Dockerfile`, with the Multi Juicer and Juice Shop images preloaded. It pushes the image to `ghcr.io/lpmi-13/multi-juicer-lab-rootfs`, checks that anyone can read it, pins its digest in `manifest.yaml`, and updates the public playground. The first run publishes `v1`. Later runs publish `v2`, `v3`, and so on. Commit the updated `manifest.yaml` afterwards.

- **First run:** new GHCR packages are private, so the script stops after the push. Set the package's visibility to Public on GitHub, then run the script again.
- **Text or setting changes only:** if you only changed `manifest.yaml`, run `bash playground/iximiuz/publish.sh --sync-remote`. It updates the playground without building an image. Use it too if a publish failed at the playground update.
- **New Multi Juicer version:** change `--version` in `manifest.yaml`, then publish. The script preloads the matching images.
- **Specific version:** pass a tag, such as `publish.sh v5`, to skip the automatic increment.
- **Different target:** set `PLAYGROUND_NAME` or `ROOTFS_IMAGE` to publish to another playground or package.

Sessions that are already running keep the version they started with.

### Make your own copy

To make your own reusable copy, download or clone this repository and create a playground from `playground/iximiuz/manifest.yaml`. To restrict the copy to your account, set the three `accessControl` lists to `[owner]` before creating it.

```bash
LAB_NAME=$(labctl playground create multi-juicer-lab --base flexbox \
  --file playground/iximiuz/manifest.yaml --quiet)
labctl playground start --open "$LAB_NAME"
```

To change the number of teams, set `config.maxInstances` in the manifest to one more than the number you want, and update the team count in the welcome text and description. Four teams fit on 2 vCPU and 4 GiB. Test larger events before you run them.

## Private development lab

The private development and benchmark scripts deploy Multi Juicer from commit `863e78b9d91461f2db9d1e3eb5d789a215dd34dd` with Juice Shop `v20.5.0`. The workspace also includes a spectator board with fixture and live replay.

Use Bash, Docker with Buildx, Helm, and an authenticated `labctl` on the workstation. The scripts default to the sibling `../multi-juicer` checkout and stage the linux/amd64 images and chart under `dist/lab`. Set `MULTI_JUICER_SRC` or `LAB_BUNDLE` to use different paths.

```bash
rtk proxy bash playground/iximiuz/build-bundle.sh
rtk proxy bash playground/iximiuz/run-lab.sh start
```

Use `run-lab.sh start k3s-bare --as-free-tier-user` when rehearsing the free profile from a paid account. The script prints the run ID before deploying, reports the effective guest sizing, imports the images into K3s, and prints the owner-only HTTPS origin. If an upload is interrupted, rerun `run-lab.sh deploy "$PLAY_ID"` and then `run-lab.sh expose "$PLAY_ID"`. Open `/multi-juicer` on the HTTPS origin while signed into Labs. Test the same URL in a signed-out window. [iximiuz Labs HTTP port exposure](https://labs.iximiuz.com/docs/playgrounds/expose-http-ports)

Get the generated password in the VM terminal and join as `admin`. The deploy script keeps upgrade credentials in a root-owned mode-`0600` file inside the VM. Keep passwords, passcodes, and session cookies out of collected results.

```bash
kubectl -n multi-juicer get secret multi-juicer-secret \
  -o 'jsonpath={.data.adminPassword}' | base64 --decode
printf '\n'
```

`run-lab.sh smoke "$PLAY_ID" team-one` checks admin authorization and creates a fresh team, waits for it to become ready, and checks the Juice Shop home page. Omit the team name for the repeatable admin-only smoke check. The test uses the VM’s NodePort and checks the Secure cookie flag. The browser sign-in adds the Labs authentication and HTTPS checks.

`run-lab.sh deploy "$PLAY_ID" 2` raises the sequential limit to two teams. On the pinned revision, the Helm value is one higher than the intended team count. Create `team-two` and use two separately signed-in browser profiles to verify that both shops remain responsive for ten minutes. Check that a third join hits the cap. Capture `run-lab.sh diagnostics "$PLAY_ID"` to a local results directory, including resource pressure, restarts, and events. Destroy disposable runs after collecting results.

### Baked root filesystem

For fully baked starts, build `playground/iximiuz/rootfs.Dockerfile` with `dist/lab` as context and `--platform linux/amd64`. Publish only approved public content. Verify anonymous access using an empty Docker configuration, then run `python3 playground/iximiuz/baked-manifest.py ghcr.io/<namespace>/<rootfs>@sha256:<digest>`. Create or update an owner-only development playground with the rendered manifest. The bounded init task installs an absent release and checks the NodePort. Inspect it with `labctl playground tasks "$PLAY_ID"`. Save the last working manifest and image digest so you can roll back. [Custom root filesystems](https://labs.iximiuz.com/docs/custom-playgrounds/custom-rootfs) · [Init tasks](https://labs.iximiuz.com/docs/custom-playgrounds/init-tasks)

### Paid rollout

Start with one 4 vCPU / 10 GiB VM and four teams, then rehearse eight if four pass. Pass `4` or `8` to `run-lab.sh deploy`. Record a simultaneous join burst, time to each team's first page, response times, restarts, memory, CPU, and disk. The upstream admission check counts deployments before creating one, so treat a burst as its own capacity test. Measure two balancers only if the first one saturates. Use the same runtime signing key for both and verify their placement during a failover rehearsal.

For multi-sitting events, persist the play and verify teams, scores, and imported images after a stop/restart. Export the scoreboard and replay independently. For a live invited roster, use an authenticated gateway and verify both an invited account and a signed-out browser. Keep the shell, Kubernetes API, webhook, and metrics reachable only by the operator. [Persistent playgrounds](https://labs.iximiuz.com/docs/playgrounds/persistent-playgrounds) · [Training access control](https://labs.iximiuz.com/docs/instructor-led-training/training-access-control)

## Benchmarks

The generated manifests cover `free-single`, `free-pair`, `paid-single`, `paid-pair`, and the optional `paid-large` shape. They pin the same Ubuntu 24.04 LTS root filesystem and bundled K3s for every case. The probe image uses Alpine 3.25. The optional Docker runner uses Grafana k6 2.4.0, the actively maintained release at implementation time. Use the same k6 version for all comparisons. [Alpine release branches](https://www.alpinelinux.org/releases/) · [k6 support policy](https://grafana.com/docs/k6/latest/reference/versioning-and-stability-guarantees/) · [k6 v2.4.0](https://github.com/grafana/k6/releases/tag/v2.4.0)

```bash
rtk docker buildx build --platform linux/amd64 --load -t lab.invalid/multi-juicer-probes:1 \
  -f benchmark/probes.Dockerfile benchmark
rtk docker save --output dist/probes.tar lab.invalid/multi-juicer-probes:1

SHAPE=paid-pair
PLACEMENT=split
OUT=results/paid-pair-split-01
rtk mkdir -p "$OUT"
rtk proxy python3 benchmark/manifest.py "$SHAPE" > "$OUT/manifest.json"
START=$(rtk proxy date +%s)
PLAY_ID=$(rtk labctl playground start --quiet --file "$OUT/manifest.json" flexbox)
BENCH_STARTED_AT=$START BENCH_MODE=paid LAB_REGION=eu BENCH_REPETITION=1 \
  rtk proxy bash benchmark/prepare.sh "$PLAY_ID" "$SHAPE" "$PLACEMENT" "$OUT"
```

Use `single` for a one-node run and `colocated` or `split` for a two-node run. Pass `1` as the final argument to prepare a one-team case. Start fresh runs to recreate the same team names and alternate placement order. Aim for three repetitions per case. Set `BENCH_MODE` to `actual-free`, `simulated-free`, or `paid` as appropriate. Add `--as-free-tier-user` on a paid account for a simulated-free run. Record start-to-cluster-ready and verify each node’s effective sizing, location, and versions before including its results.

Open the benchmark forward in a separate terminal. HTTP and the benchmark cookie profile are for this authenticated loopback tunnel. Use the secure stock profile when timing the separate private HTTPS browser path.

```bash
rtk labctl port-forward "$PLAY_ID" -m k3s-01 -L 127.0.0.1:30080:k3s-01:30080
```

```bash
SESSIONS="dist/$PLAY_ID-sessions.json"
rtk proxy python3 benchmark/session.py --sessions "$SESSIONS" create > "$OUT/provisioning.json"
rtk labctl ssh "$PLAY_ID" -- sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml \
  -n multi-juicer get pods,endpointslices -o wide > "$OUT/placement.txt"
rtk proxy bash benchmark/load.sh "$SESSIONS" "$OUT"
SAMPLE_SECONDS=600 rtk proxy bash benchmark/load.sh "$SESSIONS" "$OUT/sustained" 5
```

The default load tests offer 5, 15, and 30 requests per second with a 60-second warm-up and a 120-second sample. One in five requests reads the scoreboard, and the rest alternate between Juice Shop home pages using the team sessions. The runner checks response content and captures raw k6 samples, p50, p95, p99, error rates, successful reads per second, and dropped iterations. Use a common passing rate for the ten-minute test. The provisional comparison requires p95 at or below 500 ms on both routes, under 1% failed requests, and zero dropped iterations. [k6 constant arrival rate](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/)

Run the network test outside the application load window. Pass `--pair` only on two nodes. It tests direct pod IPs, single-endpoint Services, allowed/denied policy flows, and VM ping and TCP throughput in both directions. Sample resources on each node before and during the application window. Save node conditions and namespace events separately.

```bash
rtk labctl ssh "$PLAY_ID" -- sudo env KUBECONFIG=/etc/rancher/k3s/k3s.yaml \
  python3 - --pair < benchmark/network.py > "$OUT/network.json"
rtk labctl ssh "$PLAY_ID" -m k3s-01 -- sudo bash -s -- 10 \
  < benchmark/resource-sample.sh > "$OUT/k3s-01-load.txt"
```

For recovery, pass a single pod deletion or VM reboot as the fault command to `session.py --sessions "$SESSIONS" recover -- <command>`. For an agent reboot, place `bench-one` on the agent and `bench-two` on the server with the balancer, and verify placement before triggering the fault. On a dedicated split run, move `bench-two` with a merge patch of `{"spec":{"template":{"spec":{"affinity":null,"nodeSelector":{"kubernetes.io/hostname":"k3s-01"}}}}}` to `deployment/juiceshop-bench-two`, then wait for its rollout. The recovery sampler compares the known scoreboard before and after and records failed probes and time to three consecutive successful probes for each route. In a separate terminal capture node and pod Ready times and tunnel reconnect time. Keep the raw output for each fault as `recovery-<fault>.json`. Keep session files outside the results directory.

Build the comparative JSON from sibling result folders with `rtk proxy python3 benchmark/report.py results > results/summary.json`. Deltas use runs of the same tier mode, region and team count. The report excludes shortened load smokes from comparative rate results and includes sample counts for each summary.

## Spectator view

Run the synthetic competition locally and open `http://127.0.0.1:8040`. Select a team for score history and category totals. Replay follows event time and supports pause, scrub, and jump to latest.

```bash
rtk proxy python3 spectator/server.py
```

For live data, run the collector beside Multi Juicer or give it the origin from an authenticated loopback forward. The collector polls only the four read endpoints, persists a sanitized event stream in SQLite, and serves cached snapshots to viewers. It reconciles known team histories after a disconnect, marks stale data and possible feed gaps, and exports JSON Lines at `/api/replay.jsonl`. Set `SPECTATOR_HOST_TOKEN` in the serving process to enable pinning highlights and adding captions. Set a distinct database path and run ID for every competition run.

```bash
rtk proxy python3 spectator/server.py --run "$PLAY_ID" \
  --database "results/$PLAY_ID-spectator.sqlite3" --upstream http://127.0.0.1:30080
```

For a two-playground rehearsal, run the collector in the competition play and a second `server.py --receive` in the display play using the same competition and run IDs. Use a private bind address reachable from each play’s forwarding endpoint. Set the same `SPECTATOR_RELAY_TOKEN` in the receiver and workstation relay. Forward both endpoints to distinct loopback ports, then run `relay.py http://127.0.0.1:8041 http://127.0.0.1:8042` on the workstation. The relay resumes from its last acknowledged cursor during reconnects and can replay from the beginning after a relay-process restart. Display viewer access should go through the intended authenticated gateway.

## Verification

See [VERIFICATION.md](VERIFICATION.md) for live runs, smoke measurements, and the remaining rehearsal work. Raw local output is under `results/`.
