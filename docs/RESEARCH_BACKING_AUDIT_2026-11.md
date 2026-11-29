# Research-backing audit — Team 16 Intent-Based SDN for 5G SLA Enforcement

## 0. Repository state at audit start

~~~
git rev-parse HEAD
b6f7115a8808cb53a193594118049fe7c219ed38

git status --short
?? demo/transcripts/regression_final_demo_b3_20261122142015.csv
?? docs/HANDOFF_PROMPT.md
?? docs/Team16_Complete_Project_Guide.pdf
?? docs/Team16_SDN_Presentation.pptx
?? docs/Team16_SDN_Project_Explained.pptx
?? docs/build_complete_project_guide.py
?? docs/screenshots/
?? experiments/results/state.db.bak_before_live_20261129215115

git log --oneline -5
b6f7115 Merge pull request #13 from platynom/fix/dashboard-rtt-label
777dc75 Dashboard: label live delay as RTT and limits as one-way
4700872 Merge pull request #12 from platynom/feat/dashboard-v1-v2
246a262 Dashboard: V1 (original 7-switch setup) / V2 (switch scaling study) selector
8aaf2a6 Merge pull request #11 from platynom/feat/dashboard-scaling-mode
~~~

Branch **docs/research-backing-audit**. Scope is the existing emulated transport testbed and the effect of load, capacity and path diversity on admission and recovery. Evidence is the tracked checkout, primary references in §10, and read-only queries of the running container. The container returned Python 3.9.25, Mininet 2.3.1b4, OVS 2.17.12, Ryu 4.34, iperf3 3.9, iproute2 5.15.0 and SQLite 3.37.2 (Python library). Historical binaries may differ. See Dockerfile:7–11,25–28, requirements.txt:3–21, requirements-dev.txt:2–16 and docker-compose.yml:7–83.

## 1. V1 original configuration

**EXPERIMENT-SETTING.** Seven OVS switches, eight Mininet hosts, eight inter-switch links and eight host access links. The S1 harness runs one Ryu controller; TCP 6653 is the topology default. Host access links have no explicit rate or delay in the constructor. The inter-switch TCLink call sets max_queue_size to 1000 packets. See topology/topology_spec.py:40,64–101; topology/team16_topo.py:56–82,105; experiments/scenarios/s1_single_intent.sh:57–85; docker-compose.yml:7–15.

| Edge | Configured Mbit/s | Configured one-way ms | Inferred from plan | Source | Label |
|---|---:|---:|---|---|---|
| s1–s2 | 100 | 2 | No | topology/topology_spec.py:69 | EXPERIMENT-SETTING |
| s2–s3 | 100 | 2 | No | topology/topology_spec.py:70 | EXPERIMENT-SETTING |
| s3–s7 | 100 | 2 | Yes | topology/topology_spec.py:71 | EXPERIMENT-SETTING |
| s1–s4 | 50 | 5 | No | topology/topology_spec.py:73 | EXPERIMENT-SETTING |
| s4–s5 | 50 | 5 | No | topology/topology_spec.py:74 | EXPERIMENT-SETTING |
| s5–s7 | 50 | 5 | No | topology/topology_spec.py:75 | EXPERIMENT-SETTING |
| s1–s6 | 40 | 12 | No | topology/topology_spec.py:77 | EXPERIMENT-SETTING |
| s6–s7 | 40 | 12 | Yes | topology/topology_spec.py:78 | EXPERIMENT-SETTING |

The two inferred edges inherit adjacent link budgets and close the north and south branches (topology/topology_spec.py:13–23). For h1 to h2, the branches are s1–s2–s3–s7 (100 Mbit/s, 6 ms), s1–s4–s5–s7 (50 Mbit/s, 15 ms), and s1–s6–s7 (40 Mbit/s, 24 ms). This is configured path arithmetic (**EXPERIMENT-SETTING**), taking the minimum link rate and summing one-way delay (src/pathing/compute.py:75–91).

| Switch | Host-facing port and IPv4 suffix under 10.0.0.0/24 | Inter-switch ports | Required data ports | Label |
|---|---|---|---:|---|
| s1 | 1=h1 (.1) | 2=s2, 3=s4, 4=s6 | 4 | EXPERIMENT-SETTING |
| s2 | 1=h5 (.5) | 2=s1, 3=s3 | 3 | EXPERIMENT-SETTING |
| s3 | 1=h7 (.7) | 2=s2, 3=s7 | 3 | EXPERIMENT-SETTING |
| s4 | 1=h3 (.3) | 2=s1, 3=s5 | 3 | EXPERIMENT-SETTING |
| s5 | 1=h4 (.4) | 2=s4, 3=s7 | 3 | EXPERIMENT-SETTING |
| s6 | 1=h6 (.6) | 2=s1, 3=s7 | 3 | EXPERIMENT-SETTING |
| s7 | 1=h2 (.2), 2=h8 (.8) | 3=s3, 4=s5, 5=s6 | 5 | EXPERIMENT-SETTING |

Port numbers follow host-first link creation, followed by inter-switch tuple order. The controller repeats the derivation. See topology/topology_spec.py:69–100, topology/team16_topo.py:64–82 and src/enforcement/controller.py:414–455. Hardware port numbers would require an explicit mapping.

### Intent and experiment trace

[parameters.csv](research_backing/parameters.csv) inventories every populated field in top-level scenario, demo and generated profile YAMLs plus experiment fixtures. INT-001 requests 20 Mbit/s, 20 ms one-way planning latency and 0.5% loss over UDP/5001, strict consistency and 10 s dwell (**EXPERIMENT-SETTING**, intents/s1_urllc_baseline.yaml:5–20). The live five-intent scenario consults the submitted registry. The compose seeder is a separate service. It loads INT-010 through INT-013 and can generate demonstration measurements (scripts/seed_demo_intents.py:22–25,190–195; docker-compose.yml:46–62). The negative examples in intents/invalid test rejection and are excluded from sizing.

| Experiment | Scripted intent inputs or evidence gap |
|---|---|
| E1 | B3 fixture plus baseline-specific payload treatment (experiments/scenarios/e1_violation_duration.sh:118–130). |
| E2–E3 | Historical and current rows are registered separately (docs/FINAL_REPORT.md:165–186). S1 harness switches between S1/B2/matched-detector/B3 (experiments/scenarios/s1_single_intent.sh:99–110). Exact payload of individual historical records UNKNOWN if absent from their manifest. |
| E4 | B2 and B3 single-intent fixtures (experiments/scenarios/e4_packet_loss.sh:83–87). |
| E5 | Historical mixed versions, strict/relaxed comparison (docs/FINAL_REPORT.md:198–209). Exact individual historical input UNKNOWN from that summary. |
| E6 | S6 oscillation-trap payload (experiments/scenarios/e6_oscillation.sh:124–133), with durable accounting reported separately (docs/FINAL_REPORT.md:265–276). |
| E7 | Synthetic admission scaling (docs/FINAL_REPORT.md:222–233). |
| E8 | S1/B3 single-intent variants (experiments/scenarios/e8_control_overhead.sh:115–119). |
| E9 | Matched detector and queue binding conditions (docs/RED_ITEMS_RESPONSE_2026-11.md:194–220; experiments/scenarios/o3_queue_binding.sh:100–113). |
| E10–E11 | Detector cadence/confirmation and dwell sweeps (docs/RED_ITEMS_RESPONSE_2026-11.md:224–260). |
| E12 | Pair A/B/C strict/relaxed fixtures and offered-rate sweep (experiments/redfill/step5_e12.sh:6–24). |
| E13 | redfill_e13.yaml (experiments/scenarios/e13_false_confirmation.sh:168–172). |
| E14/E14b | Multi-intent contention, software model and live emulation (docs/RED_ITEMS_RESPONSE_2026-11.md:302–327; experiments/scenarios/e14_live_check.sh). |
| E15 | North, middle and south profiles (experiments/scenarios/e15_one_way_delay.sh:34–51). |
| E16 | Generated requests over Team 16 and Geant2012 software-model topologies (experiments/e16_topology_zoo.py; docs/RED_ITEMS_RESPONSE_2026-11.md:345–374). |

## 2. V2 E17 scaling

Every inter-switch edge has a configured **20 Mbit/s** limit and **2 ms** one-way delay. Half the endpoints attach to s1 and half to sN. At N=1 they all attach to s1. Host addresses are 10.0.0.1 through 10.0.0.H. All H={8,16,32,64} occur in Phase A. [port_feasibility.csv](research_backing/port_feasibility.csv) expands all 24 combinations and counts ports per switch. Sources: experiments/e17_scaling/topologies.py:13–34,53–80; experiments/results/e17_scaling/E17_REPORT.md:13–31.

| N | Edges or routes | Independent s1-to-sN paths | Live Phase B host counts | Label |
|---:|---|---:|---|---|
| 1 | Local switch | N/A | — | EXPERIMENT-SETTING |
| 2 | s1–s2 | 1 | — | EXPERIMENT-SETTING |
| 3 | s1–s2–s3 | 1 | 16,64 | EXPERIMENT-SETTING |
| 4 | s1–s2–s4 and s1–s3–s4 | 2 | 16,64 | EXPERIMENT-SETTING |
| 5 | s1–s2–s5, s1–s3–s5, s1–s4–s5 | 3 | — | EXPERIMENT-SETTING |
| 7 | V1's switch edges, uniform V2 settings | 3 | 16,64 | EXPERIMENT-SETTING |

The workload pairs the two halves in order. Each of H/2 UDP intents uses dport 6000+i, asks for at least 2 Mbit/s with a 50 ms planned delay limit, and uses relaxed consistency with reroute. Every fourth intent has priority 1, the rest priority 3. Phase A uses seeds 1–10. Phase B uses seed 1, five live emulated runs per cell. The burst follow-up repeated (3,64) and (4,64) five times each. These are **EXPERIMENT-SETTING** values (experiments/e17_scaling/workload.py:13–49; experiments/e17_scaling/e17_live.sh; experiments/results/e17_scaling/E17_REPORT.md:24–31,85–96,114).

Phase A computes admission/rejection, modeled utilisation and recovery, estimates rule counts and times software admission. With N=4, modeled utilisation rises 20%, 40%, 80%, 100% across the four host counts, with 37.5% rejection at H=64. Phase B measures UDP throughput and loss, installed OVS rule counts, Ryu CPU use, API admission time and live recovery. At H=64 the live emulation admitted 10/32 on the N=3 chain and 20/32 on the N=4 two-path layout. N=1 lacks an inter-switch link to fill or fail. These are observations of named experiments (**MEASURED** for actual timings and live observations); model reservations, capacity and model recovery do not establish wire results. See experiments/results/e17_scaling/E17_REPORT.md:48–77,85–100,114, plus summary_phase_a.csv, summary_phase_a_fault.csv, summary_phase_b.csv and summary_phase_b_burst.csv in that directory.

## 3. Components and service profiles

[components.csv](research_backing/components.csv) gives exact versions, settings, role and verification boundary for each component. The testbed choices in this table are **EXPERIMENT-SETTING**.

| Layer | Components | Source |
|---|---|---|
| Endpoints | Mininet host namespaces and host access links | topology/team16_topo.py:64–71 |
| Datapath | OVS, TCLink, Linux HTB and netem | topology/team16_topo.py:56–82; src/enforcement/queues.py:148–299 |
| Control and admission | Ryu, OpenFlow, Yen K=3, constraint pruning | src/enforcement/controller.py:70–75; src/pathing/compute.py:35–75 |
| Enforcement | FlowMod, cookies, queues, table-miss meter, versioned VLANs and barriers | src/enforcement/flowmod.py:203–373; src/enforcement/two_phase.py:16–173 |
| Observability | UDP echo RTT/flow byte counters, independent E15 OWD, UDP load and iperf3, fault injection and detector | src/telemetry/runtime.py:32–150; scripts/owd_probe.py:28–150; scripts/udp_load.py:15–41; scripts/inject_fault.sh:1–80 |
| Persistence | SQLite intents, paths, measurements and events | src/common/db.py:151–182,194–232,298–328,366–400 |

The pinned [5QI] source supplies the following **STANDARD-DEFINED** figures in 3GPP's own context. Static CN values come from Notes 4, 5 and 13. Mapping to a local intent is a project choice (docs/SERVICE_PROFILES.md:21–48; src/intent_manager/profiles.yaml).

| 5QI | Default priority / PDB ms / static CN PDB ms / PER / MDBV bytes | Project interpretation |
|---:|---|---|
| 82 | 19 / 10 / 1 / 10⁻⁴ / 255 | Discrete automation row used as a remote-surgery proxy. |
| 85 | 21 / 5 / 2 / 10⁻⁵ / 255 | High-voltage distribution and remote driving examples. |
| 86 | 18 / 5 / 2 / 10⁻⁴ / 1354 | Advanced-driving V2X example. |
| 2 | 40 / 150 / 20 / 10⁻³ / N/A | Conversational/live video reference. |
| 3 | 30 / 50 / 20 / 10⁻³ / N/A | Medium-voltage distribution and process monitoring example. |
| 9 | 90 / 300 / 20 / 10⁻⁶ / N/A | Non-GBR row used as an example for buffered/TCP sensor traffic. |

Application mappings, generated budgets, local priority, illustrative bandwidth reservations, and converting PER into a probe-loss proxy are **EXPERIMENT-SETTING**. The older provenance label “STANDARD” for the eMBB 50 Mbit/s reservation (docs/PARAMETER_PROVENANCE.md:143) overstates its authority: [22.261] Table 7.1-1 Note 5 gives an experienced-rate **target**. The project chooses to use that number as a reservation. Table 7.2.3.2-1 is roadside backhaul context, not an advanced-driving transport budget. [M.2410] specifies radio-interface evaluation conditions. [5QI] PER concerns the spec's link-layer loss semantics, which differ from the probe-loss observation. [Y.1541] defines UNI-to-UNI statistical objectives and provisional Classes 6/7; the crosswalk in the repo is an analogy. [G.114] provides a provisional propagation planning value. Equivalent fibre lengths in the provenance are illustrations from configured delay budgets. See docs/PARAMETER_PROVENANCE.md:20–23,34–38,618–633 and docs/SERVICE_PROFILES.md:50–89.

## 4. OpenFlow inventory

The [feature matrix](research_backing/openflow_features.csv) enumerates the active matches, instructions, actions and messages with source lines, ONF sections and per-switch status. Protocol definitions are **STANDARD-DEFINED**; project usage is **EXPERIMENT-SETTING**.

- Intent rules use eth_type, IPv4 source/destination, IP protocol, TCP or UDP destination port (reverse rule matches source port), and VLAN state for tagged/untagged versions. The installer doesn't set in_port. See src/enforcement/flowmod.py:228–255 and [OF] §§5.3, 7.2.3.
- APPLY_ACTIONS carries OUTPUT, egress SET_QUEUE, VLAN push/pop and SET_FIELD where needed. The intent installer emits no GOTO_TABLE or WRITE_ACTIONS. Table miss outputs to the controller. See src/enforcement/flowmod.py:255–287; src/enforcement/controller.py:349–380 and [OF] §§5.5, 5.9, 5.10.
- Priorities are 0 miss, 100 ordinary and 200 strict. The controller requests FlowMod additions and delete by full cookie mask, sometimes with VLAN state. See src/enforcement/controller.py:376–383; src/enforcement/flowmod.py:99–108,290–373; src/enforcement/two_phase.py:66–81 and [OF] §7.3.4.1.
- Optional miss meter is ID 1, DROP 50 pkt/s; the band carries burst_size 10 but the request uses PKTPS without BURST. See src/enforcement/controller.py:349–380 and [OF] §§5.7, 7.3.4.4.
- Barriers wait for the reply by datapath and XID. The controller handles OpenFlow errors and port-status-to-link updates. See src/enforcement/controller.py:626–738,798–827 and [OF] §§7.3.8, 7.4.3–7.4.4.
- The live telemetry runtime reads per-flow OVS n_bytes by cookie via ovs-ofctl and uses elapsed time and byte delta. Collector code can request port and flow stats. This capability is separate from actual live counter reads. See src/telemetry/runtime.py:32–46,100–125; src/telemetry/collector.py:93–153 and [OF] §§5.8, 7.3.5.
- ovs-vsctl/OVSDB provisions linux-htb QoS and Queue objects. SET_QUEUE selects an existing output queue. See src/enforcement/queues.py:180–299; src/enforcement/flowmod.py:255–282 and [OF] §§5.10, 7.3.6, [OVS], [HTB].

## 5. Hardware comparison and port fit

| Model and evaluated software | VENDOR-RATED interfaces and capacity | OpenFlow data membership and table evidence |
|---|---|---|
| HPE Aruba 2930F JL254A, AOS-S 16.11 | 48 × 10/100/1000BASE-T, 4 × 1/10GbE SFP+, 176 Gbit/s switching capacity, up to 112 Mpps. [AR-HW] | 1.3 on an enabled instance. Data ports come through member VLANs; the aggregate instance excludes management/controller VLANs. The custom-pipeline discussion lists a 16k 2930F/2930M flow ceiling and smaller TCAM table capacities depending on match groups. Exact team rule-mix capacity UNKNOWN. [AR-OF] |
| Dell S4048-ON, SmartFabric OS10 10.5.0 | 48 × 1/10GbE SFP+, 6 × 40GbE QSFP+, 1.44 Tbit/s full-duplex and 1080 Mpps. [DL-HW] | 1.3 in OpenFlow-only mode and physical interfaces join its logical instance. 54 native connectors before control and medium provisioning. Programmable breakout mapping and exact OpenFlow capacity UNKNOWN. VLAN push/pop and SET_QUEUE explicitly unsupported. [DL-OF] |
| Edgecore AS4610-54T, PicOS 4.6 candidate | 48 × 10/100/1000BASE-T, 4 × 1/10GbE SFP+, 2 × 20GbE stacking connectors excluded. 256 Gbit/s full duplex and 190 Mpps. [EC-HW] | 52 physical Ethernet data connectors before model-specific OpenFlow eligibility. PicOS 4.6 describes OpenFlow 1.3 generally [PC-OF]. Exact firmware-mode support on the AS4610-54T and Team 16 flow-table capacity UNKNOWN from opened sources. |

**Reference: Aruba 2930F JL254A running AOS-S 16.11.** Its primary docs tie the port inventory to an OpenFlow VLAN membership model and provide match, action and meter matrices. SET_QUEUE is explicitly unsupported. This makes it a documented port-sizing and protocol comparison reference with a concrete enforcement gap.

The [port table](research_backing/port_feasibility.csv) uses **47 copper ports** as a conservative conditional budget: place these in an OpenFlow member VLAN and reserve one copper port for the controller VLAN. Four SFP+ ports and the console are excluded from that budget. Membership must be configured; actual protocol compatibility is tracked separately. V1 peaks at five data ports. E17 has one count failure, **(N,H)=(1,64)**. Even all 52 native data connectors cannot directly connect 64 hosts. An equivalent configuration needs a single logical OpenFlow datapath with at least 64 usable host ports and separate controller connectivity. A second independent switch changes the test, and a stack or breakout would require proof of a single datapath with supported port mapping. See [AR-HW], [AR-OF] and the per-cell source references.

## 6. Emulation and the hardware boundary

OVS and Mininet reproduce software rule execution and configured link conditions. Linux HTB shapes outbound bandwidth, netem adds delay or loss, and the software reports rule counts and delivery measurements for the named runs. ASIC forwarding capacity, TCAM use, queue scheduling and policing precision, physical rule-install latency, and the relation between barrier replies and forwarding visibility require a physical test. A barrier orders processing of OpenFlow requests. [OF], [MN], [OVS], [HTB], [NETEM], [AR-OF].

**E14b.** Attaching OVS Linux HTB replaced the prior root qdisc. The project captures the netem parameters and restores them beneath each HTB leaf after creating the QoS, including default queue 0. The recorded live check and ten follow-up runs reported zero overcommitted links and 0% loss (**MEASURED**). See src/enforcement/queues.py:106–175,215–283; docs/RED_ITEMS_RESPONSE_2026-11.md:321–327,392,404 and saved E14_LIVE CSVs. The response identifies an ignored pre-fix console log; its contents are unavailable in the tracked evidence.

**E15.** The usual live echo probe measures RTT. Halving RTT estimates one-way delay and needs symmetry. E15 computes forward OWD from timestamps captured on a shared host kernel clock (scripts/owd_probe.py:28–65,110–150). The north fault row separates 44 ms configured one-way, 51.808 ms **measured RTT**, 25.904 ms **estimated one-way**, and 44.924 ms **measured forward OWD**. RTT/2 understated forward delay by 19.020 ms (docs/RED_ITEMS_RESPONSE_2026-11.md:339). The live detector still compares the raw RTT to the one-way planning threshold (src/telemetry/runtime.py:81–105; src/telemetry/detector.py:131–153,202–208). [IPPM-1], [IPPM-2], [TWAMP].

## 7. Research choices and gaps

[parameters.csv](research_backing/parameters.csv) tracks topology counts, configured limits, generator rates, detector settings, SLA limits and profile sources. Examples include the E4 1000 pkt/s and E12 250/1000/4000 pkt/s inputs, alpha 0.3, hysteresis 0.1, k=3, S1 dwell 10 seconds and default sampling one second. The 95% Student intervals report run uncertainty; n=10 applies to the named evaluation series and Phase A, while live Phase B uses n=5. The old fixed 250 ms drain is superseded by a path-delay-dependent drain (docs/PARAMETER_PROVENANCE.md:22; src/enforcement/controller.py:852–857). VLAN tags 100 and 101 are chosen identifiers; [VLAN] and [OF] govern tagging and protocol operations.

| Gap | Evidence | Minimum way to close it |
|---|---|---|
| End-to-end one-way compliance | Asymmetric E15 and live RTT-threshold comparison | Use independently synchronized endpoints, quantify synchronization error and compare forward samples to a one-way bound. |
| Hardware queue mapping | Aruba and Dell omit SET_QUEUE; OVS Linux HTB is software | Validate vendor-native provisioning and measure traffic selection and per-flow rates under contention. |
| Rule mix, counters, meters and barriers | Vendor tables constrain support by pipeline and exact team combination remains untested | Install the deployed rule mix; verify async notifications, error handling, meter precision, refresh rates, barrier visibility and TCAM limit. |
| 64 hosts on one switch | 64 directly attached host ports exceed the 52 native connectors | Find and verify a single programmable logical datapath with 64 usable host ports and control connectivity. |
| PicOS model mapping and historical inputs | PicOS model-specific matrix not accessible; some historical payloads not pinned in summaries | Obtain the model/mode guide or query a switch; record fixture hash, versions and exact command per retained run. |
| Physical generalization | One-controller, host-local emulation and bounded traffic | Replicate the existing comparisons with hardware test endpoints before making line-rate or deployment claims. |

## 8. Professor summary

We built a small SDN testbed to study how host load and available paths affect traffic admission and recovery after a fault. OpenFlow defines how the controller programs switches. 3GPP and IETF documents supply reference service characteristics and define what delay measurements mean. The team chose the host counts, layouts, link limits, traffic rates and detector settings so the comparisons could be repeated. The Aruba 2930F datasheet gives us a physical port and capacity reference. Its firmware guide shows a concrete gap: it lacks the queue-selection action used in the prototype. Every layout except one switch with 64 hosts fits its port budget. The software model covers the whole scaling grid. In selected cells we sent live UDP traffic through Mininet and Open vSwitch and measured throughput, loss and recovery. A separate shared-clock experiment measured forward delay and showed that halving round-trip time can underestimate it during an asymmetric fault.

## 9. Self-checks

| Check | Result |
|---|---|
| Repository line references resolve and generated values match topology and YAML anchors | PASS (historical payloads without a manifest remain UNKNOWN) |
| External citations use opened primary documents with version, page/section and short quote | PASS |
| Every CSV project-setting row has one allowed label | PASS |
| Rated, configured, measured and delay methods are distinct | PASS |
| Git diff against main contains only newly added audit documents | PASS |

## 10. Primary citation register

All entries retrieved **2026-11-29**.

| Key | Document and section | Short verified phrase |
|---|---|---|
| OF | [ONF TS-023 OpenFlow Switch Specification 1.3.5](https://opennetworking.org/wp-content/uploads/2014/10/openflow-switch-v1.3.5.pdf), §§5–7, especially §6.2 and §7.3.8 | “all prior messages have been processed” |
| MN | [Mininet TCIntf API](https://mininet.org/api/classmininet_1_1link_1_1TCIntf.html), config method, online unversioned | “delay, loss and max queue length” |
| OVS | [Open vSwitch QoS FAQ](https://docs.openvswitch.org/en/latest/faq/qos/), latest online branch, egress shaping question | “OVS supports traffic shaping” |
| HTB | [iproute2 tc-htb(8)](https://man7.org/linux/man-pages/man8/tc-htb.8.html), upstream manual, DESCRIPTION | “control of the outbound bandwidth” |
| NETEM | [iproute2 tc-netem(8)](https://man7.org/linux/man-pages/man8/tc-netem.8.html), upstream manual, DESCRIPTION | “delay, loss, duplication, and packet corruption” |
| IPPM-1 | [IETF RFC 7679 (2016)](https://www.rfc-editor.org/rfc/rfc7679.html), §3.4 | “Dst received the last bit of that packet” |
| IPPM-2 | [IETF RFC 2681 (1999)](https://www.rfc-editor.org/rfc/rfc2681.html), §2.4 | “then immediately sent a Type-P packet back to Src” |
| TWAMP | [IETF RFC 5357 (2008)](https://www.rfc-editor.org/rfc/rfc5357.html), title and §4.1 | “A Two-Way Active Measurement Protocol” |
| VLAN | [IEEE Std 802.1Q-2018](https://standards.ieee.org/ieee/802.1Q/6844/), IEEE SA scope page, Bridges and Bridged Networks | “Virtual Bridged Local Area Networks” |
| 5QI | [ETSI TS 123 501 V17.9.0, Release 17](https://www.etsi.org/deliver/etsi_ts/123500_123599/123501/17.09.00_60/ts_123501v170900p.pdf), §§5.7.3.4–5.7.3.5 and Table 5.7.4-1, printed pp. 170–174 | “Discrete Automation” |
| 22.261 | [ETSI TS 122 261 V17.10.0, Release 17](https://www.etsi.org/deliver/etsi_ts/122200_122299/122261/17.10.00_60/ts_122261v171000p.pdf), Tables 7.1-1 and 7.2.3.2-1 | “Urban macro” |
| M.2410 | [ITU-R Report M.2410-0 (2017)](https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-M.2410-2017-PDF-E.pdf), §§4.7.1, 4.8, 4.10 | “assuming unloaded conditions” |
| Y.1541 | [ITU-T Y.1541 (2011)](https://www.itu.int/rec/dologin_pub.asp?id=T-REC-Y.1541-201112-I!!PDF-E&lang=e&type=items), §§5.3.1, 5.3.2, 5.3.7, Tables 1–3 | “Upper bound on the mean IPTD” |
| G.114 | [ITU-T G.114 (2003)](https://www.itu.int/rec/dologin_pub.asp?id=T-REC-G.114-200305-I!!PDF-E&lang=e&type=items), Annex A.1, Table A.1 and Note 1 | “Optical fibre cable system, digital transmission” |
| AR-HW | [HPE Aruba Networking 2930F 48G 4SFP+ Datasheet PSN1008995546USEN](https://www.hpe.com/psnow/generateDDS/HPE%20Aruba%20Networking%202930F%2048G%204SFP%2B%20Switch%20Digital%20Data%20Sheet-PSN1008995546USEN.pdf?cc=US&deepLink=&lc=EN&oid=1008995546&prelaunch=false&prelaunchSection=&print=&softroll=0&softrollSection=), Technical specifications | “48x RJ-45 autosensing 10/100/1000 ports” |
| AR-OF | [HPE Aruba OpenFlow Administrator Guide for AOS-S 16.11](https://arubanetworking.hpe.com/techdocs/AOS-Switch/16.11/Aruba%20OpenFlow%20Administrator%20Guide%20for%20AOS-S%2016.11.pdf), Ch. 3 instance configuration and flow display, Ch. 4 meter bands, p. 66 Scale on Custom Pipeline Instance, Ch. 14 match, instruction and action tables, Ch. 15 statistics | “OFPAT_SET_QUEUE … No” |
| DL-HW | [Dell EMC S4048-ON spec sheet (2020)](https://i.dell.com/sites/doccontent/shared-content/data-sheets/en/Documents/Dell-EMC-Networking-S4048-ON-Spec-Sheet.pdf), pp. 1–3 Product Description and Performance general | “1.44Tbps (full-duplex)” |
| DL-OF | [Dell EMC SmartFabric OS10 User Guide 10.5.0](https://dl.dell.com/manuals/common/SmartFabricOS-10-5-0-UG-en-us.pdf), Supported Platforms, OpenFlow logical switch instance, Open Flow Table Support, multipart tables | “all the physical interfaces are automatically added to it” |
| EC-HW | [Edgecore AS4610-54T datasheet R09 (2021)](https://www.edge-core.com/wp-content/uploads/2023/08/AS4610-54T-R09.pdf), pp. 1, 3 Physical Ports and Performance | “Switching Capacity: 256 Gbps full duplex” |
| PC-OF | [PicOS 4.6 Configuration Guide, OpenFlow 1.3](https://pica8.atlassian.net/wiki/spaces/PicOS46/pages/435160410/PicOS%2BSupport%2Bfor%2BOpenFlow%2B1.3), Table 1 | “OpenFlow 1.3 Features Supported by PicOS” |
