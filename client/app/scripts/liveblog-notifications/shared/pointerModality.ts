import { useEffect, useState } from 'react';

const MODIFIERS = ['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'Fn', 'AltGraph'];

type KeyPress = Pick<KeyboardEvent, 'key' | 'metaKey' | 'ctrlKey' | 'altKey'>;

/** A key that moves focus or acts on it: not a modifier on its own, not a shortcut. */
export const isNavigationKey = (event: KeyPress): boolean =>
    !event.metaKey && !event.ctrlKey && !event.altKey && MODIFIERS.indexOf(event.key) === -1;

/**
 * True from a pointer press until the next navigation key. Chrome turns `:focus-visible` on for a focused
 * button when any key goes down (even a bare Shift), so the bell and avatar would show a ring after a click.
 */
export const usePointerModality = (): boolean => {
    const [pointer, setPointer] = useState(false);

    useEffect(() => {
        const onPointerDown = () => setPointer(true);
        const onKeyDown = (event: KeyboardEvent) => {
            if (isNavigationKey(event)) {
                setPointer(false);
            }
        };

        document.addEventListener('pointerdown', onPointerDown, true);
        document.addEventListener('keydown', onKeyDown, true);

        return () => {
            document.removeEventListener('pointerdown', onPointerDown, true);
            document.removeEventListener('keydown', onKeyDown, true);
        };
    }, []);

    return pointer;
};
