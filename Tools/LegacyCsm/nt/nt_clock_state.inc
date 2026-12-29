// GlassXP NT Standard PC HAL PIT/IRQ0 clock catch-up v1
// Tracks lost periodic PIT Channel 0 rollovers (from long translated frames,
// synchronous GPU/VGA work, thermal sleeps, or Master PIC IRR coalescing)
// and drains them at a bounded, paced rate once NT Standard PC HAL is active.
#define GXP_PIT0_MAX_BACKLOG_TICKS  32u
#define GXP_PIT0_MAX_BACKLOG_NS     500000000ULL
#define GXP_PIT0_MIN_PERIOD_NS      500000ULL
#define GXP_PIT0_MIN_SPACING_NS     250000ULL
#define GXP_PIT0_MAX_SPACING_NS     2000000ULL

typedef struct {
  const CSM_MACHINE  *Owner;
  CSM_U64            LastPeriod;
  CSM_U64            LastIrqNs;
  CSM_U64            Dropped;
  CSM_U32            Pending;
  CSM_U8             Programmed;
  CSM_U8             Active;
} GXP_PIT0_CLOCK;

static GXP_PIT0_CLOCK  sPit0Clock;

static void
Pit0ClockReset (
  const CSM_MACHINE  *M,
  CSM_U64            NowNs
  )
{
  CsmZeroMem (&sPit0Clock, sizeof (sPit0Clock));
  sPit0Clock.Owner     = M;
  sPit0Clock.LastIrqNs = NowNs;
}

static void
Pit0QueueBacklog (
  CSM_U64  ExtraTicks,
  CSM_U32  MaxPending
  )
{
  CSM_U32  Room;

  if (ExtraTicks == 0ULL || MaxPending == 0u) {
    return;
  }
  if (sPit0Clock.Pending >= MaxPending) {
    sPit0Clock.Dropped += ExtraTicks;
    return;
  }
  Room = MaxPending - sPit0Clock.Pending;
  if (ExtraTicks > (CSM_U64)Room) {
    sPit0Clock.Pending  = MaxPending;
    sPit0Clock.Dropped += ExtraTicks - (CSM_U64)Room;
  } else {
    sPit0Clock.Pending += (CSM_U32)ExtraTicks;
  }
}
