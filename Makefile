.PHONY: check unit ui smoke verify native-test setup
check: unit ui native-test
unit:
	/usr/bin/python3 -B -m unittest discover -v -s . -p 'test_*.py'
	$(MAKE) -C lab check
ui:
	node prototype/test-ui.cjs
smoke:
	/usr/bin/python3 -B tools/syrinx-vm-check.py
native-test:
	@if /usr/bin/python3 -B -c 'import importlib.util, sys; sys.exit(importlib.util.find_spec("PyQt5") is None)'; then \
		timeout -k 5 45 /usr/bin/python3 -B native_check.py $(NATIVE_FLAGS); \
	else echo "SKIP native Setup (optional PyQt5 unavailable)"; fi
verify: check
	$(MAKE) smoke
	$(MAKE) native-test NATIVE_FLAGS=--live
setup:
	$(MAKE) -C lab check
	/usr/bin/python3 -B native_setup.py --state .state/native-lab

.PHONY: nested
nested:
	/usr/bin/python3 -IB nested.py
