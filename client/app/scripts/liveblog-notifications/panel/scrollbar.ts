let measured: number | null = null;

/** Width a thin scrollbar takes in this browser: 0 where scrollbars overlay the content. */
export const scrollbarWidth = (): number => {
    if (measured === null) {
        const probe = document.createElement('div');

        probe.style.cssText = 'position:absolute;top:-99px;width:50px;height:50px;overflow:scroll;scrollbar-width:thin';
        document.body.appendChild(probe);
        measured = probe.offsetWidth - probe.clientWidth;
        probe.remove();
    }
    return measured;
};
