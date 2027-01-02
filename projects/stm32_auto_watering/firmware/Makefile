PROJECT     := stm32_auto_watering
BUILD_DIR   := build
INC_DIR     := Core/Inc
SRC_DIR     := Core/Src
TEST_DIR    := tests

ARM_CC      := arm-none-eabi-gcc
ARM_OBJCOPY := arm-none-eabi-objcopy
ARM_SIZE    := arm-none-eabi-size
HOST_CC     := gcc
PYTHON      := python3

LDSCRIPT    := stm32f103c8.ld

ARM_CFLAGS  := -mcpu=cortex-m3 -mthumb -std=c11 -O2 -g \
               -Wall -Wextra -Werror \
               -ffunction-sections -fdata-sections \
               -I$(INC_DIR)

ARM_LDFLAGS := -mcpu=cortex-m3 -mthumb -T$(LDSCRIPT) \
               -nostartfiles \
               -Wl,--gc-sections \
               -Wl,-Map=$(BUILD_DIR)/$(PROJECT).map \
               --specs=nano.specs --specs=nosys.specs

HOST_CFLAGS := -std=c11 -O2 -g -Wall -Wextra -Werror -DHOST_TEST -I$(INC_DIR)
SIM_CFLAGS  := -std=c11 -O2 -Wall -Wextra -Werror -DHOST_TEST -DSIM_LIB -fPIC -I$(INC_DIR)

ARM_C_SRCS := \
	$(SRC_DIR)/main.c \
	$(SRC_DIR)/stm32f103_hw.c \
	$(SRC_DIR)/soil_sensor.c \
	$(SRC_DIR)/flash_storage.c \
	$(SRC_DIR)/key_driver.c \
	$(SRC_DIR)/watering_fsm.c \
	$(SRC_DIR)/oled_ssd1306.c

ARM_S_SRCS := $(SRC_DIR)/startup_stm32f103c8.s

ARM_OBJS := $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/%.o,$(ARM_C_SRCS)) \
            $(patsubst $(SRC_DIR)/%.s,$(BUILD_DIR)/%.o,$(ARM_S_SRCS))

PORTABLE_SRCS := \
	$(SRC_DIR)/soil_sensor.c \
	$(SRC_DIR)/flash_storage.c \
	$(SRC_DIR)/key_driver.c \
	$(SRC_DIR)/watering_fsm.c \
	$(SRC_DIR)/oled_ssd1306.c

.PHONY: all clean test-host test-asan test-hw check-elf sim-lib size

all: $(BUILD_DIR)/$(PROJECT).elf $(BUILD_DIR)/$(PROJECT).hex $(BUILD_DIR)/$(PROJECT).bin size

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

$(BUILD_DIR)/%.o: $(SRC_DIR)/%.c | $(BUILD_DIR)
	$(ARM_CC) $(ARM_CFLAGS) -c $< -o $@

$(BUILD_DIR)/%.o: $(SRC_DIR)/%.s | $(BUILD_DIR)
	$(ARM_CC) -mcpu=cortex-m3 -mthumb -g -x assembler-with-cpp -c $< -o $@

$(BUILD_DIR)/$(PROJECT).elf: $(ARM_OBJS) $(LDSCRIPT)
	$(ARM_CC) $(ARM_OBJS) $(ARM_LDFLAGS) -o $@

$(BUILD_DIR)/$(PROJECT).hex: $(BUILD_DIR)/$(PROJECT).elf
	$(ARM_OBJCOPY) -O ihex $< $@

$(BUILD_DIR)/$(PROJECT).bin: $(BUILD_DIR)/$(PROJECT).elf
	$(ARM_OBJCOPY) -O binary $< $@

size: $(BUILD_DIR)/$(PROJECT).elf
	$(ARM_SIZE) -B $<
	$(PYTHON) -c '\
import json, subprocess; \
out = subprocess.check_output(["$(ARM_SIZE)", "-B", "$<"], text=True).splitlines()[1].split(); \
text, data, bss, dec = int(out[0]), int(out[1]), int(out[2]), int(out[3]); \
flash_used = text + data; ram_used = data + bss; \
sec = subprocess.check_output(["$(ARM_SIZE)", "-A", "$<"], text=True); \
secs = {}; \
[secs.__setitem__(l.split()[0], int(l.split()[1])) for l in sec.splitlines() if l.startswith(".")]; \
report = { \
  "mcu": "STM32F103C8T6", \
  "elf": "$(BUILD_DIR)/$(PROJECT).elf", \
  "hex": "$(BUILD_DIR)/$(PROJECT).hex", \
  "bin": "$(BUILD_DIR)/$(PROJECT).bin", \
  "map": "$(BUILD_DIR)/$(PROJECT).map", \
  "text_bytes": text, \
  "data_bytes": data, \
  "bss_bytes": bss, \
  "dec_bytes": dec, \
  "flash_used_bytes": flash_used, \
  "flash_usable_bytes": 64512, \
  "flash_total_bytes": 65536, \
  "flash_reserved_cfg_bytes": 1024, \
  "flash_used_pct_of_usable": round(100.0 * flash_used / 64512, 2), \
  "flash_used_pct_of_total": round(100.0 * flash_used / 65536, 2), \
  "ram_used_bytes": ram_used, \
  "ram_total_bytes": 20480, \
  "ram_used_pct": round(100.0 * ram_used / 20480, 2), \
  "sections": secs \
}; \
open("$(BUILD_DIR)/size_report.json", "w").write(json.dumps(report, indent=2) + "\n"); \
print("Wrote $(BUILD_DIR)/size_report.json")'

test-host: | $(BUILD_DIR)
	$(HOST_CC) $(HOST_CFLAGS) $(TEST_DIR)/test_firmware.c $(PORTABLE_SRCS) -o $(BUILD_DIR)/test_firmware
	./$(BUILD_DIR)/test_firmware

test-asan: | $(BUILD_DIR)
	$(HOST_CC) $(HOST_CFLAGS) -fsanitize=address,undefined -fno-omit-frame-pointer $(TEST_DIR)/test_firmware.c $(PORTABLE_SRCS) -o $(BUILD_DIR)/test_firmware_asan
	./$(BUILD_DIR)/test_firmware_asan

test-hw: | $(BUILD_DIR)
	$(HOST_CC) -std=c11 -O2 -g -Wall -Wextra -Werror -DHW_MOCK_REGS -I$(INC_DIR) $(TEST_DIR)/test_hw_mock.c $(SRC_DIR)/stm32f103_hw.c -o $(BUILD_DIR)/test_hw_mock
	./$(BUILD_DIR)/test_hw_mock

check-elf: $(BUILD_DIR)/$(PROJECT).elf
	$(PYTHON) -c '\
import re, struct, subprocess; \
out = subprocess.check_output(["arm-none-eabi-objdump", "-s", "-j", ".isr_vector", "$<"], text=True); \
raw = bytearray(); \
[raw.extend(bytes.fromhex("".join(tok for tok in line.split()[1:5] if re.fullmatch(r"[0-9a-fA-F]{8}", tok)))) for line in out.splitlines() if re.match(r"^\s+[0-9a-fA-F]+\s+[0-9a-fA-F]{8}", line)]; \
words = [struct.unpack_from("<I", raw, i)[0] for i in range(0, len(raw), 4)]; \
bad = [(i, hex(v)) for i, v in enumerate(words) if i >= 1 and v != 0 and ((v & 1) == 0 or not (0x08000000 <= v < 0x0800FC00))]; \
assert len(words) == 59, f"Expected 59 vectors, got {len(words)}"; \
assert not bad, f"Invalid IRQ vectors: {bad}"; \
print(f"Vector check PASS: {len(words)} entries, all {sum(1 for i,v in enumerate(words) if i>=1 and v!=0)} non-zero handlers have Thumb LSB=1 in [0x08000000, 0x0800FC00)")'

sim-lib: | $(BUILD_DIR)
	$(HOST_CC) $(SIM_CFLAGS) -shared $(PORTABLE_SRCS) $(SRC_DIR)/sim_bridge.c -o $(BUILD_DIR)/libwatering_core.so

clean:
	rm -rf $(BUILD_DIR)
