@echo -off

echo ==================== J804-STARTUP-NSH BEGIN ====================
map -r
dir FS1:
dir FS1:\EFI\BOOT
FS1:\EFI\BOOT\BOOTAA64.EFI
echo ==================== J804-STARTUP-NSH END ====================
