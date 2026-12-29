# Results

| Measurement | Value |
|---|---|
| Lens reprojection error | 2.2 px (0.2°), reduced from 8.4 px |
| Pointing error with the damped filter (RMS) | 3.2°, reduced from 7.3° |
| Pointing error with the damped filter, measured pose and calibrated lens (RMS) | 5.0° in a different recording |
| Face detection | Precision 1.00, recall 0.78 |
| Face detection time on the Mac | 14 ms for each frame |
| Video stream | 30 frames per second |
| Gimbal response | 0.19 s delay, 0.23 s rise time |

![Pointing error in three recordings](images/tracking.png)

![Fisheye frame, straightened view and depth](images/lens-depth.png)

![Side view of the room before and after the views are combined](images/fusion.png)

![Room map from above, with the detected faces](images/room.png)
