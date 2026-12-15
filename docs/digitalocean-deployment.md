# DigitalOcean Quickstart (6 Steps)

Provision **4 Ubuntu 24.04 LTS Droplets** (`node-a`, `node-b`, `node-c`, `bench-mon`) in one private VPC and reuse the same 3 database nodes for all 5 database candidates (`3 × s-2vcpu-4gb` + `1 × s-2vcpu-2gb` ~\$0.13/hr total, or `4 × s-2vcpu-4gb` ~\$0.14/hr total).

---

## Step 1: Create SSH Key, VPC & 4 Droplets (DigitalOcean Console)

1. **On your Mac**, print your SSH public key:
   ```bash
   [ -f ~/.ssh/id_ed25519 ] || ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
   cat ~/.ssh/id_ed25519.pub
   ```
2. **In [DigitalOcean](https://cloud.digitalocean.com/):**
   - **Settings → Security → SSH Keys:** Add the key above (`edge-bench-key`).
   - **Networking → VPC → Create VPC Network:** Pick one region (e.g., `SGP1`), manual IP range **`10.10.0.0/24`**, name `edge-bench-vpc`.
   - **Create → Droplets:**
     - **Region / VPC:** Same region + `edge-bench-vpc`
     - **Image / Size:** **Ubuntu `24.04 (LTS) x64`** · **2 vCPU / 4 GB RAM** (`s-2vcpu-4gb`) for `node-a`, `node-b`, `node-c`; **`s-2vcpu-2gb`** (or `s-2vcpu-4gb`) for `bench-mon` *(optional: `s-4vcpu-8gb` for heavy headroom)*
     - **Authentication:** Check `edge-bench-key`
     - **Advanced → User data:** Paste (replacing `<YOUR_PUB_KEY>`):
       ```yaml
       #cloud-config
       users:
         - name: ubuntu
           groups: sudo
           shell: /bin/bash
           sudo: ['ALL=(ALL) NOPASSWD:ALL']
           ssh_authorized_keys:
             - <YOUR_PUB_KEY>
       ```
     - **Quantity:** `4` Droplets named `node-a`, `node-b`, `node-c`, `bench-mon`.
3. Note each Droplet's **Private IPv4**, `bench-mon`'s **Public IPv4**, and your Mac's IP (`curl -s ifconfig.me`).

---

## Step 2: Push to GitHub & Clone onto `bench-mon`

1. **On your Mac** *(if not already pushed to GitHub)*, push your local repository and copy your SSH key to `bench-mon`:
   ```bash
   cd "/Users/dara/Downloads/CS 495 Midterm/distributed-db-benchmark"
   git init && git add . && git commit -m "Initial benchmark lab"
   git branch -M main
   git remote add origin <YOUR_GITHUB_REPO_URL>
   git push -u origin main

   export BENCH_PUB="<BENCH_MON_PUBLIC_IP>"
   scp ~/.ssh/id_ed25519 "ubuntu@${BENCH_PUB}:~/.ssh/id_ed25519"
   ssh "ubuntu@${BENCH_PUB}" "chmod 600 ~/.ssh/id_ed25519"
   ```
2. **On `bench-mon`**, clone the repository from GitHub *(add your key to GitHub or use a personal access token if the repo is private)*:
   ```bash
   ssh "ubuntu@${BENCH_PUB}"
   sudo apt-get update && sudo apt-get install -y git
   git clone <YOUR_GITHUB_REPO_URL> ~/distributed-db-benchmark
   ```

---

## Step 3: Install Tools, Map VPC IPs & Set Passwords (On `bench-mon`)

```bash
cd ~/distributed-db-benchmark
sudo apt-get install -y ansible python3-venv python3-pip
python3 -m venv .venv && source .venv/bin/activate && pip install -r benchmarks/requirements.txt

# Replace placeholders with your actual Private IPv4s, Mac IP, and profile (4gb or 8gb)
export IP_A="<NODE_A_PRIVATE_IP>" IP_B="<NODE_B_PRIVATE_IP>" IP_C="<NODE_C_PRIVATE_IP>" IP_D="<BENCH_MON_PRIVATE_IP>"
export ADMIN_IP="<YOUR_MAC_IP>" PRIV_IFACE="eth1" PROFILE="4gb"   # verify NIC name via: ip -br addr

python3 -c '
import os, pathlib
m = {"10.10.0.11": os.environ["IP_A"], "10.10.0.12": os.environ["IP_B"], "10.10.0.13": os.environ["IP_C"], "10.10.0.14": os.environ["IP_D"],
     "REPLACE_WITH_YOUR_IP/32": os.environ["ADMIN_IP"]+"/32", "private_iface=eth1": "private_iface="+os.environ["PRIV_IFACE"], "hardware_profile=4gb": "hardware_profile="+os.environ["PROFILE"]}
for d in ("infrastructure", "monitoring", "databases", "benchmarks", "scripts"):
    for p in pathlib.Path(d).rglob("*"):
        if p.is_file() and p.suffix in {".ini", ".yml", ".yaml", ".j2", ".json", ".sh", ".py", ".sql"}:
            t = p.read_text(); u = t
            for k, v in m.items(): u = u.replace(k, v)
            if u != t: p.write_text(u)
'

cat <<'EOF' > .env
export PGEDGE_USER=bench PGEDGE_PASS='ChangeMe_PgEdge2026!'
export COUCH_USER=admin  COUCH_PASS='ChangeMe_Couch2026!' COUCH_COOKIE='ChangeMe_Cookie2026'
export CASSANDRA_KS=edge_bench TIDB_USER=bench TIDB_PASS='ChangeMe_TiDB2026!'
export GALERA_USER=bench GALERA_PASS='ChangeMe_Galera2026!' GALERA_SST_PASS='ChangeMe_Sst2026!' MYSQL_EXPORTER_PASS='ChangeMe_Exp2026!'
EOF
chmod 600 .env && source .env
```

---

## Step 4: Prepare Servers & Open Grafana

On `bench-mon`:
```bash
ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/site-prepare.yml -e apply_firewall=true
ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/preflight-check.yml
ansible-playbook -i infrastructure/ansible/inventory.ini monitoring/deploy-monitoring.yml
```

On your **Mac** (second terminal), tunnel Grafana & Prometheus:
```bash
ssh -N -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 "ubuntu@${BENCH_PUB}"
```
Open **`http://localhost:3000`** (`admin` / `admin`) for Grafana and **`http://localhost:9090/targets`** for Prometheus.

---

## Step 5: Deploy, Benchmark & Build Charts (On `bench-mon`)

```bash
for DB in couchdb pgedge cassandra tidb mariadb-galera; do
  ./scripts/deploy.sh "$DB" --reset --profile "$PROFILE" --single-node
  ./scripts/benchmark.sh "$DB" --tests 1 --runs 3 --profile "$PROFILE" --records 50000

  ./scripts/deploy.sh "$DB" --reset --profile "$PROFILE"
  ./scripts/benchmark.sh "$DB" --tests 2,3,4,5,6,7 --runs 3 --profile "$PROFILE" --records 50000
done
# Note: Pass --records 100000 if you prefer larger dataset runs.

./scripts/collect-results.sh
python3 scripts/generate_charts.py
```

---

## Step 6: Download Results & Destroy Droplets

On your **Mac**:
```bash
rsync -avz "ubuntu@${BENCH_PUB}:~/distributed-db-benchmark/results/" \
  "/Users/dara/Downloads/CS 495 Midterm/distributed-db-benchmark/results/"
```

Then in DigitalOcean: **Destroy** `node-a`, `node-b`, `node-c`, `bench-mon`, and delete `edge-bench-vpc` to stop hourly billing.
