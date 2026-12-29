// Only the current DevLock owner can publish a request. Use a separate
// state for an accepted request, so shutdown cannot reclaim it mid-call.
static struct {
  CSM_U32 State, Size, Value;
  CSM_U16 Port;
  CSM_BOOL Write;
} GxpPort;

CSM_U32 GxpBspPort (CSM_MACHINE *M, CSM_U16 Port, CSM_U32 Size, CSM_U32 Val, CSM_BOOL Write) {
  GxpPort.Port = Port;
  GxpPort.Size = Size;
  GxpPort.Value = Val;
  GxpPort.Write = Write;
  __atomic_store_n(&GxpPort.State, 1u, __ATOMIC_RELEASE);
  while (__atomic_load_n(&GxpPort.State, __ATOMIC_ACQUIRE) != 0u) {
    if (!M->Running) {
      CSM_U32 Expected = 1u;
      if (__atomic_compare_exchange_n(&GxpPort.State, &Expected, 0u, 0,
                                       __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) return 0xffffffffu;
    }
  }
  return GxpPort.Value;
}

void GxpPortService (CSM_MACHINE *M) {
  if (__atomic_load_n(&GxpPort.State, __ATOMIC_ACQUIRE) != 1u) return;
  CSM_U32 Expected = 1u;
  if (!__atomic_compare_exchange_n(&GxpPort.State, &Expected, 2u, 0,
                                   __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) return;
  if (GxpPort.Write) CsmIoWriteUnlocked(M, GxpPort.Port, GxpPort.Size, GxpPort.Value);
  else GxpPort.Value = CsmIoReadUnlocked(M, GxpPort.Port, GxpPort.Size);
  __atomic_store_n(&GxpPort.State, 0u, __ATOMIC_RELEASE);
}
