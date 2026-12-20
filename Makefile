PYTHON := python3 -B
SCRIPTS := console/init console/assistant console/medium console/menu console/network console/photon
IMAGE := dist/$(shell $(PYTHON) -c 'from build import STEM; print(STEM)').img

.PHONY: check image verify test-boot release

check:
	$(PYTHON) verify.py --source
	$(PYTHON) -m unittest discover -s tests
	@for f in $(SCRIPTS); do busybox ash -n "$$f" || exit 1; done
	shellcheck $(SCRIPTS) tools/actionlint
	grub-script-check console/grub.cfg
	sh tools/actionlint

image:
	$(PYTHON) console.py

verify:
	$(PYTHON) verify.py

test-boot:
	$(PYTHON) tests/uefi.py $(IMAGE) --case smoke

release: check
	$(PYTHON) release.py
