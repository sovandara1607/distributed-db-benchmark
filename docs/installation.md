# Installation Guide (DigitalOcean & Local macOS)

This guide covers end-to-end provisioning and installation of the **Distributed Database Benchmarking Laboratory** on **DigitalOcean** *(recommended for final academic measurements)* and **local macOS** *(for development and functional testing)*.

---

## 1. Prerequisites & Cost Overview

- **Local Workstation Tools:** `ssh`, `rsync`, `curl`, and an SSH key pair (`~/.ssh/id_ed25519`).
- **DigitalOcean CLI:** `doctl` (`brew install doctl`) and a DigitalOcean Personal Access Token.
- **Local Virtualization (Optional):** `multipass` (`brew install --cask multipass`) and `ansible` (`brew install ansible`).

### Droplet Sizing & Estimated Hourly Cost (DigitalOcean)

| Profile | DigitalOcean Slug | Specs (Each × 4 Droplets) | Approx. Cost (4 Droplets) | Recommended Use |
| :--- | :--- | :--- | :--- | :--- |
| **Recommended Uniform (`8gb`)** | `s-4vcpu-8gb` | 4 vCPU, 8 GB RAM, 160 GB SSD | ~\$0.071/hr each (~**\$0.29/hr** total) | Full research runs across all 5 DBs (prevents TiDB/Cassandra OOMs) |
| **Fallback (`4gb`)** | `s-2vcpu-4gb` | 2 vCPU, 4 GB RAM, 80 GB SSD | ~\$0.036/hr each (~**\$0.14/hr** total) | Budget runs (`--profile 4gb`); TiDB/Cassandra run with strict memory caps |

> **Billing Tip:** Destroy all Droplets and the temporary VPC as soon as you `rsync` `results/` back to your laptop (Step A.9). A full 10-hour experiment session on `s-4vcpu-8gb` costs under **\$3**.

---

## Part A — DigitalOcean Installation (Recommended)

### A.1 Authenticate `doctl` & Upload Your SSH Key

```bash
brew install doctl
doctl auth init   # Paste your DigitalOcean API token

# Generate an SSH key if you do not already have one
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519

# Import key into DigitalOcean
doctl compute ssh-key import edge-bench-key --public-key-file ~/.ssh/id_ed25519.pub
SSH_KEY_ID=$(doctl compute ssh-key list --format ID,Name --no-header | awk '$2=="edge-bench-key"{print $1}')
echo "SSH_KEY_ID=$SSH_KEY_ID"
```

### A.2 Create a Dedicated Private VPC (`10.10.0.0/24`)

Select a single region close to you (e.g., `sgp1`, `nyc1`, `fra1`, `sfo3`):

```bash
REGION="sgp1"

VPC_UUID=$(doctl vpcs create \
  --name edge-bench-vpc \
  --region "$REGION" \
  --ip-range "10.10.0.0/24" \
  --format ID --no-header)

echo "VPC_UUID=$VPC_UUID"
```

### A.3 Launch Four Ubuntu 24.04 LTS Droplets

DigitalOcean Droplets log in as `root` by default, whereas our Ansible playbooks and **TiUP** expect a non-root `ubuntu` sudo user. Pass a cloud-init file to create `ubuntu` automatically on boot:

```bash
cat <<EOF > /tmp/do-cloud-init.yaml
#cloud-config
users:
  - name: ubuntu
    groups: sudo
    shell: /bin/bash
    sudo: ['ALL=(ALL) NOPASSWD:ALL']
    ssh_authorized_keys:
      - $(cat ~/.ssh/id_ed25519.pub)
EOF

SIZE="s-4vcpu-8gb"   # Or s-2vcpu-4gb for the 4gb fallback profile

doctl compute droplet create node-a node-b node-c bench-mon \
  --size "$SIZE" \
  --image ubuntu-24-04-x64 \
  --region "$REGION" \
  --vpc-uuid "$VPC_UUID" \
  --ssh-keys "$SSH_KEY_ID" \
  --user-data-file /tmp/do-cloud-init.yaml \
  --wait
```

List the assigned **Public** and **Private VPC** IPs:

```bash
doctl compute droplet list --format Name,PublicIPv4,PrivateIPv4,Status
```

Record the four `PrivateIPv4` addresses (`IP_A`, `IP_B`, `IP_C`, `IP_D`) and `bench-mon`'s `PublicIPv4` (`BENCH_PUB`).

### A.4 Push to GitHub, Copy SSH Key & Clone onto `bench-mon` (Server D)

Executing Ansible and benchmarks directly from `bench-mon` keeps all database and Prometheus traffic inside the 1 Gbps private VPC:

1. **On your Mac** *(if your local repository is not on GitHub yet)*, push it and copy your SSH key so `bench-mon` can manage `node-a`, `node-b`, and `node-c`:

```bash
cd "/Users/dara/Downloads/CS 495 Midterm/distributed-db-benchmark"
git init && git add . && git commit -m "Initial distributed DB benchmark lab"
git branch -M main
git remote add origin <YOUR_GITHUB_REPO_URL>
git push -u origin main

BENCH_PUB="<BENCH_MON_PUBLIC_IP>"

# Copy SSH key to bench-mon so Ansible/TiUP/partition.sh can reach node-a/b/c
scp ~/.ssh/id_ed25519 "ubuntu@${BENCH_PUB}:~/.ssh/id_ed25519"
ssh "ubuntu@${BENCH_PUB}" "chmod 600 ~/.ssh/id_ed25519"
```

2. **SSH into `bench-mon` and clone from GitHub** *(use an HTTPS token or deploy key if the repository is private)*:

```bash
ssh "ubuntu@${BENCH_PUB}"
sudo apt-get update && sudo apt-get install -y git
git clone <YOUR_GITHUB_REPO_URL> ~/distributed-db-benchmark
cd ~/distributed-db-benchmark
```

### A.5 Install Dependencies & Align DigitalOcean VPC IPs on `bench-mon`

Inside `~/distributed-db-benchmark` on `bench-mon`:

1. **Install Ansible and Python benchmark dependencies:**

```bash
sudo apt-get install -y ansible python3-venv python3-pip
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r benchmarks/requirements.txt
```

2. **Check the private VPC interface name** (`eth1` on most Droplets, or `enp...`):

```bash
ip -br addr
```

3. **Map the default lab IPs (`10.10.0.11–14`) to your assigned DigitalOcean `PrivateIPv4` values and set your Mac's public IP (`ADMIN_IP`):**

```bash
export IP_A="<NODE_A_PRIVATE_IP>"
export IP_B="<NODE_B_PRIVATE_IP>"
export IP_C="<NODE_C_PRIVATE_IP>"
export IP_D="<BENCH_MON_PRIVATE_IP>"
export ADMIN_IP="<YOUR_MAC_PUBLIC_IP>"      # Check via: curl -s ifconfig.me
export PRIV_IFACE="eth1"                    # Adjust if 'ip -br addr' differs
export PROFILE="8gb"                        # Or "4gb" if using s-2vcpu-4gb

python3 - <<'PY'
import os, pathlib

mapping = {
    "10.10.0.11": os.environ["IP_A"],
    "10.10.0.12": os.environ["IP_B"],
    "10.10.0.13": os.environ["IP_C"],
    "10.10.0.14": os.environ["IP_D"],
    "REPLACE_WITH_YOUR_IP/32": f"{os.environ['ADMIN_IP']}/32",
    "private_iface=eth1": f"private_iface={os.environ['PRIV_IFACE']}",
    "hardware_profile=8gb": f"hardware_profile={os.environ['PROFILE']}",
}

root = pathlib.Path(".")
for folder in ("infrastructure", "monitoring", "databases", "benchmarks", "scripts"):
    for p in (root / folder).rglob("*"):
        if p.is_file() and p.suffix in {".ini", ".yml", ".yaml", ".j2", ".json", ".sh", ".py", ".sql"}:
            txt = p.read_text(encoding="utf-8")
            updated = txt
            for old, new in mapping.items():
                updated = updated.replace(old, new)
            if updated != txt:
                p.write_text(updated, encoding="utf-8")
                print(f"Updated {p}")
PY
```

4. **Create `.env` credentials** (excluded by `.gitignore`):

```bash
cat <<'EOF' > .env
export PGEDGE_USER=bench
export PGEDGE_PASS='ChangeMe_PgEdge2026!'
export COUCH_USER=admin
export COUCH_PASS='ChangeMe_Couch2026!'
export COUCH_COOKIE='ChangeMe_CouchCookie2026'
export CASSANDRA_KS=edge_bench
export TIDB_USER=bench
export TIDB_PASS='ChangeMe_TiDB2026!'
export GALERA_USER=bench
export GALERA_PASS='ChangeMe_Galera2026!'
export GALERA_SST_PASS='ChangeMe_Sst2026!'
export MYSQL_EXPORTER_PASS='ChangeMe_Exp2026!'
EOF
chmod 600 .env
source .env
```

> Also update `NODE_A_IP`, `NODE_B_IP`, `NODE_C_IP`, `BENCH_MON_IP` in `.env` if your assigned IPs differ from `10.10.0.11–14` (the Python snippet above already updates `config.py` defaults too).

### A.6 Bootstrap Infrastructure & Monitoring (Phases 2 & 3)

```bash
# Phase 2: OS tuning, chrony NTP, sysctl/ulimits, SSH hardening, UFW firewall, systemd slices
ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/site-prepare.yml \
  -e apply_firewall=true

# Pre-flight check: verifies Ubuntu 24.04, <2ms clock skew, and disk/network baseline hints
ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/preflight-check.yml \
  --tags all,io_net_baseline

# Phase 3: Node Exporter (all hosts) + Prometheus, Pushgateway, Grafana (bench-mon)
ansible-playbook -i infrastructure/ansible/inventory.ini monitoring/deploy-monitoring.yml
```

*(Optional but recommended)* Take a DigitalOcean snapshot of `node-a`, `node-b`, `node-c` right after Phase 3 succeeds for instant clean resets between candidates.

### A.7 Access Grafana & Prometheus From Your Mac

Keep ports `3000` and `9090` private behind an SSH tunnel run from your Mac:

```bash
ssh -N -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 "ubuntu@${BENCH_PUB}"
```

- **Grafana:** `http://localhost:3000` (default login `admin` / `admin`; change on first sign-in).
- **Prometheus:** `http://localhost:9090` (verify all 4 `node_exporter` targets are `UP` under **Status → Targets**).

### A.8 Run All Five Database Benchmarks (Phases 4–7)

On `bench-mon` (with `source .env && source .venv/bin/activate`):

```bash
for CANDIDATE in pgedge couchdb cassandra tidb mariadb-galera; do
  # Stage A: Test 1 single-node baseline
  ./scripts/deploy.sh "$CANDIDATE" --reset --profile "$PROFILE" --single-node
  ./scripts/benchmark.sh "$CANDIDATE" --tests 1 --runs 3 --profile "$PROFILE" --records 100000

  # Stage B: Tests 2-7 full 3-node cluster
  ./scripts/deploy.sh "$CANDIDATE" --reset --profile "$PROFILE"
  ./scripts/benchmark.sh "$CANDIDATE" --tests 2,3,4,5,6,7 --runs 3 --profile "$PROFILE" --records 100000
done

# Phase 7: Aggregate statistics, Markdown tables, and 6 comparison charts
./scripts/collect-results.sh
python3 scripts/generate_charts.py
```

### A.9 Download Results & Destroy Droplets

From your Mac, sync all raw/processed data and PNG charts locally, then delete the cloud resources to stop hourly billing:

```bash
rsync -avz "ubuntu@${BENCH_PUB}:~/distributed-db-benchmark/results/" \
  "/Users/dara/Downloads/CS 495 Midterm/distributed-db-benchmark/results/"

# Destroy Droplets and VPC once rsync finishes
doctl compute droplet delete node-a node-b node-c bench-mon --force
doctl vpcs delete "$VPC_UUID" --force
```

---

## Part B — Local Installation on macOS (Multipass)

Use Multipass for **functional testing and development** on a 16 GB Mac (`~11 GB` total allocated across 4 VMs). Because all 4 VMs share one host CPU and SSD, do not use local VM throughput numbers as final research results for TiDB or Cassandra.

### B.1 Install Multipass & Ansible

```bash
brew install --cask multipass
brew install ansible
```

### B.2 Launch Four Ubuntu 24.04 LTS VMs

```bash
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519

cat <<EOF > /tmp/multipass-init.yaml
#cloud-config
users:
  - name: ubuntu
    sudo: ['ALL=(ALL) NOPASSWD:ALL']
    shell: /bin/bash
    ssh_authorized_keys:
      - $(cat ~/.ssh/id_ed25519.pub)
EOF

multipass launch 24.04 --name node-a    --cpus 2 --memory 3G --disk 25G --cloud-init /tmp/multipass-init.yaml
multipass launch 24.04 --name node-b    --cpus 2 --memory 3G --disk 25G --cloud-init /tmp/multipass-init.yaml
multipass launch 24.04 --name node-c    --cpus 2 --memory 3G --disk 25G --cloud-init /tmp/multipass-init.yaml
multipass launch 24.04 --name bench-mon --cpus 2 --memory 2G --disk 20G --cloud-init /tmp/multipass-init.yaml

multipass list
```

### B.3 Configure IPs & Run Functional Smoke Tests

1. Use the `192.168.64.x` (or bridge) IPs printed by `multipass list` with the same Python IP-mapping helper from **Step A.5** (leaving `apply_firewall=false` locally and setting `PROFILE="4gb"`).
2. Copy the repository and SSH key onto `bench-mon` (or run Ansible directly from your Mac against the Multipass IPs):

```bash
cd "/Users/dara/Downloads/CS 495 Midterm/distributed-db-benchmark"
python3 -m venv .venv && source .venv/bin/activate
pip install -r benchmarks/requirements.txt

ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/site-prepare.yml
ansible-playbook -i infrastructure/ansible/inventory.ini monitoring/deploy-monitoring.yml

# Fast 1-run functional verification (5,000 records)
./scripts/deploy.sh couchdb --profile 4gb
./scripts/benchmark.sh couchdb --tests 1,2,3,4,5,6 --runs 1 --profile 4gb --records 5000 --skip-clock-check
```

When done locally, clean up with:

```bash
multipass delete node-a node-b node-c bench-mon && multipass purge
```

---

## Part C — Verification & Common Troubleshooting

### Quick Health Checks

```bash
# On bench-mon:
curl -sf http://127.0.0.1:9090/-/healthy && echo "Prometheus OK"
curl -sf http://127.0.0.1:9091/-/healthy && echo "Pushgateway OK"
curl -sf http://127.0.0.1:3000/api/health && echo "Grafana OK"

# Check clock skew across all 4 servers (< 2.0 ms required):
ansible all -i infrastructure/ansible/inventory.ini -b -m shell -a "chronyc tracking | grep 'System time'"
```

### Common Pitfalls

- **DigitalOcean Private Interface Name:** Some Droplet images name the VPC NIC `enp7s0` instead of `eth1`. Check `ip -br addr` before running `wan-emulation.sh`.
- **Dynamic VPC IPs:** Never skip Step A.5's IP alignment—Prometheus targets, Galera `gcomm://`, Cassandra `seeds`, and `partition.sh` must all match the actual `PrivateIPv4` addresses assigned by DigitalOcean.
- **UFW Lockout Prevention:** Always verify `admin_cidr` in `inventory.ini` matches your real public IP before passing `-e apply_firewall=true` (otherwise DigitalOcean's web console is required to regain SSH).
- **4 GB Fallback OOMs:** On `s-2vcpu-4gb`, monitor `dmesg -T | grep -i oom` during TiDB and Cassandra Test 3/5/6 runs; upgrade to `s-4vcpu-8gb` if any daemon is killed by the Linux OOM-killer.
