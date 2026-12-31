/**
 * The path this panel's server is reached under, for every address the panel
 * builds for it: '' on the system's own address, `/tunnel/<id>` when the page
 * came through the cloud's Remote Access (`/tunnel/<id>/panel/`).
 *
 * Every request, socket, frame and picture the panel points at its own server
 * starts with it. An address built without it works on the local network and
 * misses through Remote Access, where the cloud forwards only what is under
 * the session's path.
 *
 * Read from the page's address each time it is asked, never once at start-up.
 */
export function basePath() {
    return location.pathname.split('/panel')[0] || '';
}

/**
 * The images a picture of something outside the project is drawn with, by name
 * (the Programmer's picture of a collection, whose images are not among the
 * project's), or null when the panel draws the project. Such a picture is
 * drawn with these and no others: what it shows can come from a file anybody
 * made, and an address in it would be asked for as soon as it is looked at.
 */
let pictureImages = null;

export function setPictureImages(images) {
    pictureImages = images && typeof images === 'object' ? images : null;
}

/** All of an image written as an address, and nothing before or after it: its type, then its bytes. */
const WRITTEN_IMAGE = /^data:image\/([a-z0-9.+-]+;base64,[A-Za-z0-9+/]+={0,2})$/;

/** One of those as an address, '' when it is not there or not an image. */
function pictureImage(ref) {
    const name = ref.startsWith('assets://') ? ref.slice('assets://'.length) : '';
    const url = Object.hasOwn(pictureImages, name) ? pictureImages[name] : '';
    const written = typeof url === 'string' ? WRITTEN_IMAGE.exec(url) : null;
    return written ? `data:image/${written[1]}` : '';
}

/**
 * The address of a project asset (`assets://<name>`), or the reference as it
 * is when it names an address already. The name is encoded, since a legal
 * asset name may hold a space or a `#`, and asset names are flat, so
 * encodeURIComponent is safe; the Programmer's getAssetUrl builds the same.
 *
 * A reference that is not text names no picture (a number only a
 * hand-edited or generated file carries): '' for it, as for an empty one,
 * and every caller draws no picture for ''.
 */
export function assetUrl(ref) {
    if (typeof ref !== 'string' || !ref) return '';
    if (pictureImages) return pictureImage(ref);
    if (ref.startsWith('assets://')) {
        const name = encodeURIComponent(ref.slice('assets://'.length));
        return `${basePath()}/api/projects/default/assets/${name}`;
    }
    return ref;
}
