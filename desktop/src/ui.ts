/** Shared pressable behaviour: release flash. */
export function press(btn: HTMLElement) {
  btn.addEventListener("pointerup", () => {
    btn.classList.remove("flash"); void btn.offsetWidth; btn.classList.add("flash");
  });
  btn.addEventListener("animationend", () => btn.classList.remove("flash"));
}
