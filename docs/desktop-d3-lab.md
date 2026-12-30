# D3 Windows Server evaluation lab

Current status is **DEFERRED — TARGET ENVIRONMENT UNAVAILABLE**. This runbook is retained for future multi-session support verification. No VM was provisioned.

Use one Windows Server 2022 Standard Evaluation guest with Desktop Experience and the Remote Desktop Session Host role. Run both sessions inside this guest. The laptop's Windows 11 Home installation is the RDP client. A successful test verifies cross-session ownership and handoff on the guest. Record the guest OS and any CPU-only model placement separately from the laptop's native Windows 11 and GPU results.

## Host and guest setup

1. Choose an NTFS drive with at least 80 GB free as a lab planning allowance. Keep the ISO, VM and virtual disk there. On JARVIS, the existing C and D volumes had about 27.9 and 12.7 GiB free. Both are on the same internal disk.
2. Install the Windows build of [Oracle VirtualBox](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/installation.html) and obtain the official [Windows Server 2022 evaluation ISO](https://www.microsoft.com/en-us/evalcenter/download-windows-server-2022). The installer may require administrator approval and a network driver installation. Complete the guest installer and set its administrator password locally.
3. Start with four virtual CPUs, 8 GiB RAM and a dynamically allocated 64 GiB disk. Select Standard Evaluation with Desktop Experience. Activate and update the guest using Microsoft's evaluation instructions. Keep the VM on NAT. Add a TCP forward with host IP `127.0.0.1`, host port `53389`, and guest port `3389`. Leave bridged networking off. [VirtualBox NAT forwarding](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/networkingdetails.html)
4. In elevated guest PowerShell install the session host role with `Install-WindowsFeature RDS-RD-Server -IncludeManagementTools` and restart if requested. Enable Remote Desktop with Network Level Authentication. Create one dedicated password-protected local test account and add it to Remote Desktop Users. Use the documented RDS evaluation or licensing configuration applicable to the lab. [Microsoft workgroup RDS setup](https://learn.microsoft.com/en-us/troubleshoot/windows-server/remote/install-rds-host-role-service-without-connection-broker) · [RDS licensing](https://learn.microsoft.com/en-us/windows-server/remote/remote-desktop-services/rds-license-session-hosts)
5. In guest Local Group Policy, under Computer Configuration → Administrative Templates → Windows Components → Remote Desktop Services → Remote Desktop Session Host → Connections, set **Restrict Remote Desktop Services users to a single Remote Desktop Services session** to **Disabled**. Run `gpupdate /force`. [Microsoft policy reference](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-admx-terminalserver#ts_single_session)
6. Launch two ordinary RDP connections from the host with `mstsc.exe /v:127.0.0.1:53389`, both signed in as the dedicated guest user. Verify with `query session` and `whoami /user` that they have different interactive session IDs and the same SID. If a connection reconnects to the original session, fix that before running NOVA.

## Test and evidence

Use branch `feat/nova-owned-ollama-service` at `d8690ad` or record the exact later revision tested. Stage a clean source checkout, matching Windows release executable, Python 3.12 with core dependencies, WebView2 and Ollama in the guest. Copy the locally installed Gemma model manifest and its blobs as a private guest fixture. Keep host settings, credentials, browser profiles and live model stores outside guest sharing. If using the transferred release, start it from the guest source root and configure the guest Python and model paths as described in the [milestone 03 report](desktop-owned-service.md).

1. Start NOVA in A and wait for ready status. Record A's SID, session ID, NOVA PID, owned Ollama listener PID and port, and the job PIDs.
2. Launch the same executable in B. Verify the switch-session notice and record that A's host and listener still own the service. Check that B did not start an owned Python or Ollama process.
3. Close A normally. Verify unload, an empty job and removal of its listener. Keep B's Windows session signed in.
4. Relaunch in B. Verify a new owner in B and a listening dedicated Ollama instance. Close it and verify cleanup. Save the relevant diagnostics after each stage because subsequent launches replace them.

D3 remains open until both ownership and handoff pass. Milestone 04 remains on hold.
