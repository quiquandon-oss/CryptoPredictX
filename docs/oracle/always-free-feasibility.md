> **SUPERSEDED — OUT OF SCOPE — DO NOT EXECUTE**
>
> Owner decision: Oracle Cloud and Google Cloud are excluded from CryptoPredict X. This document is retained only as historical evidence. Do not use it to assess, provision, configure, recover, or deploy infrastructure. No Oracle resource or host is authorised.
>
> Active direction: Supabase + Rust, with GitLab for source control and CI. The €0 feasibility gate is deferred to production-data validation. This does not authorise paid services, new accounts, billing changes, resource creation, or deployment.

---

# Oracle Always Free feasibility assessment

**Work package:** WP01 — QUI-34  
**Assessment date:** 2026-12-12  
**Revision:** 2 — addresses independent review on MR !2 (A1 source conflict, boot-volume minimum, backup wording)  
**Status:** PRE-FLIGHT ONLY — NO ORACLE RESOURCES CREATED  
**Cost requirement:** €0 additional monthly cost  
**Repository used:** `crypto-group9311650/Crypto-project`  
**Branch:** `feat/qui-34-oracle-preflight`

## 1. Executive assessment

The proposed single Oracle Ampere A1 VM is technically feasible within the published Always Free compute allowance:

- Shape: `VM.Standard.A1.Flex`
- CPU: 2 OCPUs total
- Memory: 12 GB total
- Operating system: Ubuntu LTS for ARM64 (AArch64)
- Services: PostgreSQL, FastAPI, Caddy, monitoring, and a restricted GitLab Runner

Oracle documents this compute allowance for Always Free tenancies. Oracle also lists Ubuntu as an Always Free-eligible A1 image. Ubuntu's Oracle image guide confirms that supported LTS images are available for both x86_64 and AArch64.

**This is not an account-level approval to provision.** The home region, A1 quota, available host capacity, account state, existing resource use, and current network cost display are unknown. Mark all of them **NEEDS OWNER VERIFICATION**.

The €0 requirement can only be accepted if every selected resource is shown as Always Free eligible in the owner's tenancy and the final cost review shows no chargeable resource. Do not upgrade the account or use trial credits to bypass a limit or capacity shortage.

## 2. Official limits and verified facts

| Resource | Published Always Free allowance | Design impact |
|---|---:|---|
| Ampere A1 compute | 1,500 OCPU-hours and 9,000 GB-hours monthly; equivalent to 2 OCPUs and 12 GB RAM for an Always Free tenancy | Use one 2 OCPU / 12 GB VM only |
| A1 instances | One 2 OCPU instance or up to two 1 OCPU instances | Prefer one VM to avoid split operations |
| Block storage | 200 GB combined boot and block volumes, in the home region | Keep boot volume at the 50 GB default; reserve remaining capacity |
| Boot volume | 50 GB default. Oracle's Always Free page is inconsistent on the minimum: one section states 47 GB; the detailed block-volume section states 50 GB | 50 GB boot volume |
| Volume backups | Five combined boot-volume and block-volume backups | Use a small, tested backup rotation |
| Object Storage | 20 GB combined in an Always Free-only account; paid/trial accounts have tier-specific allowances | Do not depend on it until account state and tier are verified |
| Outbound data transfer | 10 TB per month Always Free | Expected project traffic is well below this; monitor usage |
| VCN | Up to two VCNs for an Always Free-only tenancy | One VCN is sufficient |
| Network Load Balancer | One Always Free Network Load Balancer | Not required for the initial single-VM design |
| Bastion | OCI Bastion is listed as free | Optional for restricted SSH access |
| Idle A1 reclamation | Oracle may reclaim an instance meeting all published idle tests over a 7-day period | Treat the VM as non-durable; keep external GitLab source and tested backups |

Oracle's current Always Free page states that compute instances and Always Free block volumes must be created in the tenancy's home region. It also states that the A1 compute and memory allowance is shared across the tenancy. Existing use by other A1 instances reduces the capacity available to this project.

**Source conflict — A1 allowance:** Oracle's documentation is inconsistent:

- The Always Free Resources page states 1,500 OCPU-hours and 9,000 GB-hours per month. It equates this to 2 OCPUs and 12 GB for Always Free tenancies.
- The Arm-Based Compute page still states 3,000 OCPU-hours and 18,000 GB-hours per month.

Use the Always Free Resources page as the tenancy-specific authority. Do not infer a 4 OCPU / 24 GB Always Free entitlement. The A1 quota shown in the owner's Console is decisive. Do not create A1 resources outside the 2 OCPU / 12 GB aggregate limit.

## 3. Home region, quota and capacity checks

**Account-specific status: NEEDS OWNER VERIFICATION.**

Before any provisioning:

1. Sign in to the OCI Console.
2. Open the tenancy details and record the home region. The home region is fixed for the tenancy.
3. Switch the Console to that home region.
4. Open **Governance & Administration → Limits, Quotas and Usage**.
5. Check Compute limits for the A1 core count and memory. Record the limit, current use, and available amount.
6. Check Block Volume usage and backup usage. Include boot volumes and volumes from other projects.
7. Check the list of existing A1 instances. Confirm that the proposed 2 OCPU / 12 GB allocation does not exceed the tenancy-wide Always Free limit.
8. Use the Console's capacity information, where available, for `VM.Standard.A1.Flex`. A quota does not guarantee physical host capacity.
9. During a later, separately authorised provisioning step, if Oracle returns `Out of host capacity`, do not upgrade. Try another availability domain in the home region if one exists, omit a fault-domain selection, or wait and retry later.

Oracle states that capacity is dynamic by shape, region, availability domain and fault domain. A capacity error is not proof that the account quota is exhausted.

## 4. Proposed configuration

| Setting | Proposed value | Gate |
|---|---|---|
| Region | Tenancy home region only | NEEDS OWNER VERIFICATION |
| Shape | `VM.Standard.A1.Flex` | Always Free label required |
| OCPUs | 2 | Must be within unused A1 quota |
| Memory | 12 GB | Must be within unused A1 quota |
| Image | Current Ubuntu LTS, AArch64 / ARM64 | Confirm the exact image is marked Always Free eligible in Console |
| Boot volume | 50 GB | Confirm Always Free label |
| Extra block volume | None at first | Add only after storage and cost review |
| Database | PostgreSQL on the same VM; bind to localhost/private interface only | No public database port |
| API | FastAPI behind Caddy | Expose only required HTTPS endpoint |
| Scheduler | systemd timers or cron | No paid scheduler service |
| CI | Private GitLab CI | GitLab CI runs tests; it is not the permanent hourly scheduler |
| Runner | Self-hosted runner on the VM, dedicated unprivileged account | Protected deployment jobs only; no untrusted MR code |
| Deployment | Manual protected deployment job, health check and rollback | No automatic production deployment |
| SSH | Key-only access; restrict source addresses; prefer OCI Bastion if it meets the operating need | Verify access and cost before enabling |
| PostgreSQL ingress | Deny from public network | Mandatory |

### Storage plan

Start with the default 50 GB boot volume. Keep PostgreSQL data on this volume during the feasibility stage. Do not add a separate block volume until measured data growth requires it.

The tenancy allowance is 200 GB total for boot and block volumes combined. Five volume backups are shared across boot and block volumes. When the five-backup quota is full, a new backup attempt fails. Do not create paid backups. Backup count and volume size must be monitored. Do not assume that a snapshot, backup, or volume outside the home region is free.

Use GitLab as the source-of-truth for code and configuration. Database backups must be encrypted, tested, and stored within a verified free allowance. A local backup on the same VM is not a disaster-recovery backup.

## 5. Network and security design

Use one VCN and one subnet. Do not expose PostgreSQL (TCP 5432) to the internet.

Recommended rules:

- Permit inbound HTTPS only if the selected public endpoint is confirmed to be free.
- Permit SSH only from an owner-controlled source IP, or use OCI Bastion after verifying the tenancy's free eligibility.
- Do not create a NAT Gateway, paid load balancer, paid firewall, VPN, or other network service unless the Console confirms its Always Free status and the owner approves it.
- Do not assume that a public IPv4 address is free merely because the VM shape is Always Free. Confirm the price shown for the exact public-IP resource before assigning it.
- Keep outbound access limited to required package repositories, market-data providers, and GitLab.
- Apply host firewall rules and OCI Network Security Groups or security lists.
- Use TLS for public application traffic.
- Store secrets outside the repository. Do not put credentials in GitLab source, issues, Notion, Linear, or AI chat.
- Disable password-based SSH. Use key-based authentication and a non-root administrative account.
- Run PostgreSQL under its service account. Run the GitLab Runner under a separate unprivileged account.
- Restrict runner tags and protected branches. Do not run untrusted merge-request pipelines on the production host.
- Keep a manual deployment approval gate. A successful CI pipeline is not permission to deploy.

A single VM with Caddy can avoid the need for a load balancer. However, the cost and availability of the required public endpoint remain **NEEDS OWNER VERIFICATION**. If no public endpoint can be used at €0, stop and present a no-public-ingress alternative for owner review. Do not create a paid network resource to solve this.

## 6. Ubuntu ARM64 availability

Oracle's Always Free A1 image list includes Ubuntu. The Ubuntu documentation states that supported Ubuntu LTS releases are available for AArch64 / ARM64 on Oracle Cloud.

During provisioning, select an Ubuntu LTS image that:
- is AArch64 / ARM64;
- is supported and has not reached end of life;
- is marked **Always Free Eligible** in the OCI Console.

Do not select an image that carries a licence charge. Record the exact Ubuntu release, image build, architecture and image OCID after the owner authorises provisioning.

## 7. Idle instance reclamation risk

Oracle may reclaim idle Always Free compute instances. Oracle's published test uses a 7-day period. All listed conditions must be true:

- CPU utilisation at the 95th percentile is below 20%;
- network utilisation is below 20%;
- memory utilisation is below 20% for A1 shapes.

This risk applies to the A1 VM. A low-traffic forecasting service could meet these conditions. A systemd timer or cron schedule does not guarantee that the VM will remain above Oracle's thresholds.

Mitigations:
- Keep the repository and deployment instructions in GitLab.
- Back up PostgreSQL data and test restoration.
- Monitor CPU, memory and network usage.
- Keep an owner-visible recovery procedure.
- Do not generate artificial load to avoid reclamation.
- Accept that Oracle can reclaim the VM. Do not treat Always Free compute as a durable hosting guarantee.

## 8. Cost-risk register

| Risk | Potential cost or impact | Control |
|---|---|---|
| A1 allocation above 2 OCPUs / 12 GB | Paid compute or resource reclamation after trial | Enforce aggregate tenancy limit; do not upgrade |
| A1 instance outside home region | Standard compute charges | Use home region only |
| A1 quota used by another VM | No capacity remains for this project | Owner checks all existing A1 usage |
| Paid image or licence | Image/licence charge | Select Ubuntu LTS marked Always Free eligible |
| Boot/block volumes above 200 GB | Storage charges | Keep total at or below 200 GB |
| Volumes outside home region | Standard block-volume charges | Create volumes in home region only |
| Five-backup Always Free quota full | Oracle states that a new backup attempt fails when the free quota is full. Oracle does not state that a sixth backup becomes paid | Stay within five backups. Paid backups are prohibited. Owner verifies backup count in the Console |
| Public IPv4 address | Potential hourly charge | Verify exact resource pricing before assignment |
| NAT Gateway, paid load balancer or other network service | Hourly or bandwidth charges | Do not create unless explicitly verified free |
| Outbound transfer above free allowance | Data transfer charge | Monitor usage; remain below 10 TB/month |
| Object Storage allowance mismatch | Storage or request charges | Verify account state and tier before use |
| Logging, monitoring or other metered service over allowance | Service charges | Use only documented free limits; monitor usage |
| Trial credits or account upgrade | Can enable paid resources and later charges | Prohibited by project governance |
| Capacity workaround using another region or paid shape | Paid compute | Stop; wait or use another home-region availability domain |
| Idle VM reclamation | Loss of compute availability | Maintain tested backup and rebuild procedure |

**Cost acceptance rule:** No resource may be created unless the Console marks it Always Free eligible or the official pricing and account-specific limits prove that its total cost is €0. If the cost is unclear, stop.

## 9. Owner verification checklist

All items below are **NEEDS OWNER VERIFICATION**:

- [ ] OCI account is active and in an Always Free-only state, or its trial/paid status is known.
- [ ] Tenancy home region is recorded.
- [ ] A1 quota shows at least 2 OCPUs and 12 GB memory available.
- [ ] No other A1 instance consumes the allowance.
- [ ] A1 capacity is available in the home region.
- [ ] Total boot and block volume usage leaves at least 50 GB available.
- [ ] Backup usage leaves room within the five-backup allowance.
- [ ] Ubuntu LTS ARM64 image is shown as Always Free eligible.
- [ ] Public endpoint and IPv4 pricing are confirmed as €0, or a no-public-ingress design is accepted.
- [ ] Any Bastion or other network component is confirmed as free.
- [ ] No paid resources or trial-credit dependencies are required.
- [ ] Owner accepts the idle reclamation risk and recovery model.

## 10. Provisioning acceptance criteria

Provisioning is a separate task and is not authorised by this assessment. When separately approved, the work must pass all criteria:

1. One `VM.Standard.A1.Flex` instance runs in the home region.
2. The instance uses no more than 2 OCPUs and 12 GB RAM in total across the tenancy.
3. The selected Ubuntu ARM64 image is Always Free eligible.
4. All boot and block volumes remain within the 200 GB home-region allowance.
5. Backup count remains within five.
6. The Console cost view shows no paid resource and no projected charge for the selected configuration.
7. PostgreSQL accepts connections only from localhost or private trusted interfaces.
8. Only the required application endpoint is exposed.
9. SSH uses keys and restricted access.
10. GitLab CI runs tests. The production runner uses a dedicated unprivileged account and protected jobs.
11. Deployment requires a manual approval step.
12. Health checks and rollback are documented and tested.
13. A backup restore test passes.
14. Monitoring records CPU, memory, network and storage use.
15. A rebuild procedure exists if Oracle reclaims the instance.

## 11. STOP conditions

Stop. Do not provision or change the account if any of these conditions applies:

- The home region is unknown.
- The A1 quota is insufficient or already used.
- A1 capacity is unavailable.
- The required Ubuntu image is not Always Free eligible.
- The required network endpoint or security component may create a charge.
- Storage or backup usage exceeds the free allowance.
- The Console shows any paid resource, charge, upgrade prompt or trial-credit dependency.
- The only proposed workaround is Pay As You Go, another paid plan, a different region, or a paid shape.
- The owner cannot confirm that the selected resources cost €0.

Report the blocker in QUI-34. Do not bypass it.

## 12. Repository and governance notes

The Notion and Linear project records use the project name **CryptoPredict X / cryptopredict-x**. The currently accessible private GitLab repository is **crypto-group9311650/Crypto-project**. This assessment is committed to that existing repository. No repository rename or project identity change is included.

The GitLab access-test branches and the previously reported open test merge request are not part of this assessment. They are not deleted or closed by this change. Record and reconcile them separately in QUI-34.

The current GitLab connector can create branches and commits. The existence of those permissions does not establish a protected-branch approval policy. The main-branch protection and deployment approval configuration must be checked and implemented as a separate governed control. Do not merge this assessment MR.

## 13. Official sources

1. Oracle — Always Free Resources: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
2. Oracle — OCI Free Tier and trial end: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm
3. Oracle — Resolving Out of Host Capacity: https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/troubleshooting-out-of-host-capacity.htm
4. Oracle — Compute Shapes: https://docs.oracle.com/en-us/iaas/Content/Compute/References/computeshapes.htm
5. Oracle — Arm-Based Compute: https://docs.oracle.com/en-us/iaas/Content/Compute/References/arm.htm
6. Oracle — Public IP Addresses: https://docs.oracle.com/en-us/iaas/Content/Network/Tasks/managingpublicIPs.htm
7. Oracle — Cloud Price List: https://www.oracle.com/cloud/price-list/
8. Ubuntu — Find Ubuntu images on Oracle Cloud: https://ubuntu.com/docs/oracle/oracle-how-to/find-ubuntu-images/

---

**Assessment result: CONDITIONALLY FEASIBLE — NOT APPROVED FOR PROVISIONING.**

The published Always Free compute and storage limits support the proposed single-VM design in principle. Account-specific quota, capacity, public endpoint cost and all selected resource eligibility still require owner verification.
