# To do

Work that is agreed and not yet done. One entry per piece of work: what it is for, and what done looks like. Whoever lands the work deletes its entry in the same change; `CHANGELOG.md` holds what shipped.

- [ ] **A guide to set up a macOS CI machine**, in the `machine-setup` skill beside the Linux CI container guide. The agent asks what kind of Mac it is (physical, a virtual machine, in the cloud), gives the person only the steps that need one, and does the rest over SSH: disk check, accounts, power and updates, Xcode, tools, and the runners last. Done when a machine has been set up from it end to end.
- [ ] **VPN options, and help to set up Tailscale**, in the same skill, linked from the Linux and the macOS guide. The agent checks whether the machine is reachable already, explains the options in plain words, recommends one, and walks the person through it. A CI Mac gets the command-line version as a system service, because the app needs somebody logged in. Done when both guides link to it and a machine has been joined to a network from it.
